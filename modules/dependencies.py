import re
from collections import defaultdict
from datetime import datetime, timezone

from modules.analysis_data import resolve_mr_reference

DEPENDENCY_PATTERN = re.compile(
    r"\b(?:(?P<negation>no[^\S\r\n]+longer|not|never|\w+n['’]t|не)[^\S\r\n]+)?"
    r"(?:depends?[^\S\r\n]+on|blocked[^\S\r\n]+by|blocked(?=[^\S\r\n]*[:!])"
    r"|requires?|требует|зависит[^\S\r\n]+от|заблокирован)\b"
    r"(?:[^\S\r\n]*:[^\S\r\n]*|[^\S\r\n]+)",
    re.IGNORECASE,
)
REFERENCE_TOKEN = re.compile(r"[^\s,;]+")
REFERENCE_SEPARATOR = re.compile(
    r"[^\S\r\n]*(?:[,;][^\S\r\n]*(?:(?:and|и)[^\S\r\n]+)?"
    r"|(?<!\S)(?:and|и)[^\S\r\n]+)",
    re.IGNORECASE,
)
PROJECT_PATH = r"(?:[\w.%~-]+/)+[\w.%~-]+"
REFERENCE_PATTERN = re.compile(
    rf"(?:https?://[^/\s]+/(?P<url_path>{PROJECT_PATH})/-/merge_requests/"
    rf"(?P<url_iid>[0-9]+)(?:[?#]\S*)?"
    rf"|(?:(?P<path>{PROJECT_PATH})?)!(?P<iid>[0-9]+))",
    re.IGNORECASE,
)



def _parse_date(value):
    if not value:
        return None

    try:
        date = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if date.tzinfo is None:
            return None

        return date.astimezone(timezone.utc)

    except (ValueError, TypeError, AttributeError):
        return None

def _collect_notes(dataset, merge_requests):
    notes_by_id = {
        mr["id"]: list(mr.get("notes") or [])
        for mr in merge_requests
    }

    # В нормализованном датасете комментарии
    # уже прикреплены к MR.
    if dataset.get("analysis_schema_version") is not None:
        return notes_by_id

    # Поддержка исходного dataset.json.
    all_mrs = dataset.get("merge_requests", [])

    for discussion in dataset.get("discussions", []):
        mr_id = discussion.get("mr_id")
        iid = discussion.get("mr_iid")
        project_id = discussion.get("project_id")

        if mr_id is not None:
            matches = [
                mr for mr in all_mrs
                if mr["id"] == mr_id
            ]
        else:
            matches = [
                mr for mr in all_mrs
                if mr["iid"] == iid
                and (
                    project_id is None
                    or mr["project_id"] == project_id
                )
            ]

        if len(matches) != 1:
            continue

        mr_id = matches[0]["id"]

        if mr_id in notes_by_id:
            notes_by_id[mr_id].extend(
                discussion.get("notes") or []
            )

    return notes_by_id

def _extract_references(text):
    if not isinstance(text, str):
        return

    for statement in DEPENDENCY_PATTERN.finditer(text):
        if statement["negation"]:
            continue
        references = []
        position = statement.end()
        evidence_end = position
        while token_match := REFERENCE_TOKEN.match(text, position):
            token = token_match[0].rstrip(".")
            match = REFERENCE_PATTERN.fullmatch(token)
            if match:
                path = match["path"] or match["url_path"]
                references.append((token, path, int(match["iid"] or match["url_iid"])))
            elif "!" in token or token.lower().startswith(("http://", "https://")):
                references.append((token, None, None))
            else:
                break

            evidence_end = token_match.end()
            if token_match[0].endswith("."):
                break
            separator = REFERENCE_SEPARATOR.match(text, evidence_end)
            if separator is None:
                break
            position = separator.end()

        evidence = text[statement.start():evidence_end].strip()
        for token, path, iid in references:
            yield token, path, iid, evidence


def _resolve_reference(iid, path, project_id, projects, by_iid, by_project_iid):
    if iid is None:
        return None, "invalid_reference"

    if path is not None:
        if path not in projects:
            return None, "project_not_found"
        if len(projects[path]) != 1:
            return None, "ambiguous_reference"
        project_id, = projects[path]
        candidates = by_project_iid.get((project_id, iid), ())
        if len(candidates) == 1:
            return candidates[0], None
        if not candidates:
            return None, "not_found"
    else:
        candidates = by_project_iid.get((project_id, iid)) or by_iid.get(iid, ())
        blocker = resolve_mr_reference(candidates, iid, project_id=project_id)
        if blocker is not None:
            return blocker, None
        if not candidates:
            return None, "not_found"

    return None, "ambiguous_reference"


def find_dependencies(dataset: dict, as_of: str) -> dict:
    cutoff = _parse_date(as_of)
    if cutoff is None:
        raise ValueError("Invalid as_of date")

    all_by_iid = defaultdict(list)
    by_project_iid = defaultdict(list)
    dates = {}
    merge_requests = []
    for mr in dataset.get("merge_requests", []):
        all_by_iid[mr["iid"]].append(mr)
        by_project_iid[mr["project_id"], mr["iid"]].append(mr)
        created_at = _parse_date(mr.get("created_at"))
        dates[mr["id"]] = created_at
        if created_at is None or created_at <= cutoff:
            merge_requests.append(mr)

    projects = defaultdict(set)
    for project in dataset.get("projects", []):
        if project.get("path_with_namespace"):
            projects[project["path_with_namespace"]].add(project["id"])
    dependencies = {}
    seen_details = defaultdict(set)
    unresolved = {}
    diagnostics = []
    dated_warnings = []
    notes_by_id = _collect_notes(dataset, merge_requests)

    def add_dependencies(mr, text, source_kind, date=None, note_id=None):
        target = mr["id"]
        time_basis = "unknown"
        detected_at = None
        if date is not None:
            detected_at = date.isoformat().replace("+00:00", "Z")
            time_basis = "note_timestamp" if source_kind == "comment" else "creation_time_estimate"

        found = False
        for token, path, iid, evidence in _extract_references(text):
            found = True
            blocker, reason = _resolve_reference(
                iid, path, mr["project_id"], projects, all_by_iid, by_project_iid
            )
            if blocker is not None:
                blocker_date = dates[blocker["id"]]
                if blocker["id"] == target:
                    reason = "self_reference"
                elif blocker_date is not None and blocker_date > cutoff:
                    reason = "not_created_as_of"
            if reason is not None:
                key = (target, token, evidence, detected_at, reason)
                unresolved.setdefault(key, {
                    "type": "unresolved_reference",
                    "target": target,
                    "iid": iid,
                    "evidence": evidence,
                    "reference": token,
                    "detected_at": detected_at,
                    "time_basis": time_basis,
                    "reason": reason,
                })
                continue

            source = blocker["id"]
            detail = {
                "source_kind": source_kind,
                "text": evidence,
                "detected_at": detected_at,
                "time_basis": time_basis,
                "note_id": note_id,
            }
            pair = (source, target)
            detail_key = tuple(detail.values())
            if detail_key in seen_details[pair]:
                continue
            seen_details[pair].add(detail_key)
            edge = dependencies.setdefault(pair, {
                "source": source,
                "target": target,
                "type": "explicit",
                "evidence": evidence,
                "detected_at": detected_at,
                "time_basis": time_basis,
                "evidence_details": [],
            })
            edge["evidence_details"].append(detail)
            previous_date = _parse_date(edge["detected_at"])
            prefer_comment = date == previous_date and time_basis == "note_timestamp"
            if date is not None and (
                previous_date is None or date < previous_date
                or (prefer_comment and edge["time_basis"] != "note_timestamp")
            ):
                edge.update(evidence=evidence, detected_at=detected_at, time_basis=time_basis)
        return found

    for mr in sorted(merge_requests, key=lambda mr: mr["id"]):
        created_at = dates[mr["id"]]
        has_reference = add_dependencies(mr, mr.get("description"), "description", created_at)

        for note in notes_by_id[mr["id"]]:
            if note.get("system"):
                continue
            note_date = _parse_date(note.get("created_at"))
            if note_date is None:
                if any(_extract_references(note.get("body"))):
                    has_reference = True
                    dated_warnings.append({
                        "type": "unknown_comment_date", "target": mr["id"], "note_id": note.get("id"),
                        "evidence": note.get("body"),
                    })
            elif note_date <= cutoff:
                has_reference |= add_dependencies(
                    mr, note.get("body"), "comment", note_date, note.get("id")
                )

        labels = mr.get("labels") or []
        for label in labels:
            has_reference |= add_dependencies(mr, label, "label", created_at)
        if not has_reference and any(
            isinstance(label, str) and label.strip().casefold() == "blocked" for label in labels
        ):
            diagnostics.append({
                "mr_id": mr["id"],
                "type": "blocked_without_reference",
                "message": "Blocked label without explicit MR reference",
            })
    return {
        "nodes": sorted({mr["id"] for mr in merge_requests}),
        "dependencies": [dependencies[key] for key in sorted(dependencies)],
        "warnings": [
            {field: item[field] for field in ("type", "target", "iid", "evidence")}
            for item in unresolved.values()
            if item["reason"] in ("not_found", "ambiguous_reference", "not_created_as_of")
        ] + dated_warnings,
        "unresolved_references": list(unresolved.values()),
        "diagnostics": diagnostics,
    }
