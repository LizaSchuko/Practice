"""Convert GitLab REST responses into the existing MergeFlow dataset contract."""
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import json

from modules.analysis_data import normalize_datetime
from modules.gitlab_client import GitLabClient, GitLabError


MAX_DATASET_BYTES = 20 * 1024 * 1024
IMPORT_WORKERS = 4


def _id(record, key):
    value = record.get(key)
    if type(value) is not int or value <= 0:
        raise GitLabError(f"GitLab returned an invalid {key}.")
    return value


def _date(value):
    try:
        return normalize_datetime(value)
    except ValueError:
        raise GitLabError("GitLab returned an invalid timestamp.") from None


def _actor(source, users):
    if not isinstance(source, dict) or type(source.get("id")) is not int:
        return {}
    actor = {key: source.get(key) for key in ("id", "username", "name")}
    users.setdefault(actor["id"], {**actor, "actor_type": "unknown", "role": None})
    return actor


def _moment(value):
    return datetime.fromisoformat(value)


def _first_review(discussions, author_id, created, ended):
    """Proxy: first visible non-system comment by another known account."""
    if author_id is None:
        return None
    start = _moment(created)
    end = _moment(ended) if ended else None
    earliest = None
    for discussion in discussions:
        for note in discussion["notes"]:
            if (note["system"] or note["author"].get("id") in (None, author_id)
                    or not note["created_at"]):
                continue
            moment = _moment(note["created_at"])
            if moment < start or (end is not None and moment > end):
                continue
            if earliest is None or moment < earliest[0]:
                earliest = (moment, note["created_at"])
    return earliest[1] if earliest else None


def _optional_list(fetch, *, allow_missing, warnings, message):
    try:
        return fetch(), True
    except GitLabError as error:
        if not allow_missing or error.status not in (401, 403, 404):
            raise
        warnings.append(message)
        return [], False


def _closed_date(client, project_id, iid, detail, warnings, allow_missing):
    if detail.get("state") != "closed":
        return None
    if detail.get("closed_at"):
        return _date(detail["closed_at"])
    try:
        events = client.state_events(project_id, iid)
    except GitLabError as error:
        if error.status not in ((401, 403, 404) if allow_missing else (403, 404)):
            raise
        events = []
    dates = [_date(event["created_at"]) for event in events
             if event.get("state") == "closed" and event.get("created_at")]
    if not dates:
        warnings.append(f"MR !{iid}: closing time unavailable.")
    return max(dates, key=_moment, default=None)


def _convert_mr(client, project_id, item, allow_missing):
    users, diffs, warnings = {}, [], []
    iid = _id(item, "iid")
    mr_id = _id(item, "id")
    detail = {**item, **client.merge_request(project_id, iid)}
    if detail.get("id") != mr_id or detail.get("project_id") != project_id:
        raise GitLabError("GitLab returned inconsistent merge request identifiers.")
    author = _actor(detail.get("author"), users)
    created = _date(detail.get("created_at"))
    if created is None:
        raise GitLabError("GitLab returned a merge request without a creation date.")
    merged = _date(detail.get("merged_at"))
    closed = _closed_date(client, project_id, iid, detail, warnings, allow_missing)
    if detail.get("state") == "merged" and merged is None:
        warnings.append(f"MR !{iid}: merge completion time unavailable.")
    mr_discussions = []
    seen_notes = set()
    raw_discussions, discussions_known = _optional_list(
        lambda: client.discussions(project_id, iid), allow_missing=allow_missing,
        warnings=warnings, message=f"MR !{iid}: discussions unavailable without access; review and comment dependencies may be incomplete.",
    )
    for discussion in raw_discussions:
        notes = []
        raw_notes = discussion.get("notes")
        if not isinstance(raw_notes, list):
            raise GitLabError("GitLab returned an invalid discussion.")
        for note in raw_notes:
            if not isinstance(note, dict):
                raise GitLabError("GitLab returned an invalid note.")
            note_id = _id(note, "id")
            if note_id in seen_notes:
                continue
            seen_notes.add(note_id)
            notes.append({
                "id": note_id,
                "author": _actor(note.get("author"), users),
                "created_at": _date(note.get("created_at")),
                "system": bool(note.get("system")),
                "resolvable": bool(note.get("resolvable")),
                "resolved": bool(note.get("resolved")),
                "body": note.get("body") or "",
            })
        mr_discussions.append({"id": discussion.get("id"), "mr_id": mr_id,
                               "mr_iid": iid, "project_id": project_id, "notes": notes})

    raw_diffs, diffs_known = _optional_list(
        lambda: client.diffs(project_id, iid), allow_missing=allow_missing,
        warnings=warnings, message=f"MR !{iid}: changed files unavailable without access.",
    )
    paths = sorted({file[field] for file in raw_diffs for field in ("old_path", "new_path")
                    if isinstance(file.get(field), str) and file[field]})
    expected = detail.get("changes_count")
    count = str(expected or "0")
    if diffs_known and (count.endswith("+") or (count.isdigit() and int(count) > len(raw_diffs))):
        warnings.append(f"MR !{iid}: GitLab may have limited the returned file list.")
    if diffs_known and expected is None and not paths:
        warnings.append(f"MR !{iid}: changed file data is not available or the MR is empty.")
    diffs.extend({"mr_id": mr_id, "mr_iid": iid, "project_id": project_id,
                  "file_path": file_path} for file_path in paths)
    row = {
        "id": mr_id, "iid": iid, "project_id": project_id,
        "title": detail.get("title") or "",
        "description": detail.get("description") or "",
        "author": author,
        "created_at": created, "updated_at": _date(detail.get("updated_at")),
        "merged_at": merged, "closed_at": closed,
        "first_review_at": _first_review(mr_discussions, author.get("id"), created, merged or closed),
        "state": detail.get("state") or "unknown",
        "target_branch": detail.get("target_branch"),
        "source_branch": detail.get("source_branch"),
        "labels": detail.get("labels") or [],
        "files": paths if diffs_known and (paths or expected in (0, "0")) else None,
        "review_data_known": discussions_known,
        "discussions_known": discussions_known,
        "file_data_complete": diffs_known and not count.endswith("+")
            and (not count.isdigit() or int(count) <= len(raw_diffs))
            and (bool(paths) or expected in (0, "0")),
        "web_url": detail.get("web_url"),
    }
    return row, users, mr_discussions, diffs, warnings


def _convert(client, reference, progress, *, allow_missing=False,
             period_start=None, period_end=None, workers=1):
    project = client.project(reference)
    project_id = _id(project, "id")
    path = project.get("path_with_namespace")
    if not isinstance(path, str) or not path:
        raise GitLabError("GitLab did not return a project path.")
    if period_start is not None or period_end is not None:
        listed = client.merge_requests(project_id, period_start=period_start, period_end=period_end)
    else:
        listed = client.merge_requests(project_id)
    if not listed:
        raise GitLabError("There are no merge requests in the selected scope. Choose another period or project.")
    seen_mrs = set()
    for item in listed:
        mr_id = _id(item, "id")
        if mr_id in seen_mrs:
            raise GitLabError("Duplicate merge request returned by GitLab; try importing again.")
        seen_mrs.add(mr_id)
    if progress:
        progress(0, len(listed))
    users, mrs, discussions, diffs, warnings = {}, [], [], [], []
    payload_bytes = 0

    def convert(item):
        return _convert_mr(client, project_id, item, allow_missing)

    def collect(rows):
        nonlocal payload_bytes
        for row, actors, notes, files, notices in rows:
            new_actors = [actor for key, actor in actors.items() if key not in users]
            for records in ([row], new_actors, notes, files, notices):
                payload_bytes += sum(len(json.dumps(record, ensure_ascii=False).encode("utf-8"))
                                     for record in records)
            if payload_bytes > MAX_DATASET_BYTES:
                raise GitLabError("Imported dataset exceeds 20 MB. Choose a shorter period.")
            for key, actor in actors.items():
                users.setdefault(key, actor)
            mrs.append(row)
            discussions.extend(notes)
            diffs.extend(files)
            warnings.extend(notices)
            if progress:
                progress(len(mrs), len(listed))

    if workers == 1:
        collect(map(convert, listed))
    else:
        # Keep the work queue bounded, preserve deterministic ordering, and update
        # Streamlit progress only in the calling thread.
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for offset in range(0, len(listed), workers):
                collect(executor.map(convert, listed[offset:offset + workers]))
    snapshot = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    result = {
        "users": list(users.values()),
        "projects": [{"id": project_id, "name": project.get("name") or path,
                      "path": project.get("path"), "path_with_namespace": path}],
        "merge_requests": mrs, "discussions": discussions, "diffs": diffs,
        "pipelines": [], "releases": [],
        "gitlab_import": {
            "project_path": path,
            "snapshot": snapshot,
            "review_basis": "first_external_visible_comment",
            "warnings": warnings,
            "selection": {"updated_after": period_start, "updated_before": period_end,
                          "include_open": True},
        },
    }
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_DATASET_BYTES:
        raise GitLabError("Imported dataset exceeds 20 MB. No partial analysis was saved.")
    return f"GitLab · {path}", result


def import_gitlab_project(reference, token="", progress=None, period_start=None,
                          period_end=None, *, client=None, workers=None):
    """Return (dataset name, raw dataset), using an isolated API client."""
    if period_start is not None or period_end is not None:
        period_start = _date(period_start)
        period_end = _date(period_end)
        if not period_start or not period_end or _moment(period_start) > _moment(period_end):
            raise GitLabError("Select a valid import period.")
    if workers is not None and (type(workers) is not int or not 1 <= workers <= IMPORT_WORKERS):
        raise GitLabError("Invalid import worker count.")
    options = dict(allow_missing=not token.strip(), period_start=period_start, period_end=period_end)
    if client is not None:
        return _convert(client, reference, progress, workers=workers or 1, **options)
    with GitLabClient(token) as gitlab:
        return _convert(gitlab, reference, progress, workers=workers or IMPORT_WORKERS, **options)
