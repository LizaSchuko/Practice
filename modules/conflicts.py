from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from modules.analysis_data import normalize_datetime


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid datetime value: {value!r}")
    normalized = normalize_datetime(value.strip())
    if normalized is None:
        raise ValueError(f"Invalid datetime value: {value!r}")
    if isinstance(normalized, datetime):
        dt = normalized
    elif isinstance(normalized, str):
        candidate = normalized.strip()
        if candidate.endswith("Z"):
            candidate = candidate[:-1] + "+00:00"
        dt = datetime.fromisoformat(candidate)
    else:
        raise ValueError(f"Unsupported normalized datetime type: {type(normalized)!r}")

    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"Datetime must include timezone offset: {value!r}")
    return dt.astimezone(timezone.utc)


def _parse_as_of_dt(as_of: Any) -> datetime:
    if as_of is None:
        raise ValueError("as_of must not be None")
    if not isinstance(as_of, str) or not as_of.strip():
        raise ValueError(f"Invalid as_of value: {as_of!r}")
    parsed = _parse_iso_dt(as_of)
    if parsed is None:
        raise ValueError(f"Invalid as_of value: {as_of!r}")
    return parsed


def _format_iso_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _deduplicate_mrs(merge_requests: list[Any]) -> list[dict[str, Any]]:
    seen_ids: set[Any] = set()
    result: list[dict[str, Any]] = []
    for mr in merge_requests:
        if not isinstance(mr, dict):
            continue
        mr_id = mr.get("id")
        if mr_id is None or mr_id in seen_ids:
            continue
        seen_ids.add(mr_id)
        result.append(mr)
    return result


def _prepare_merge_requests(dataset: Any, as_of_dt: datetime) -> dict[Any, dict[str, Any]]:
    if not isinstance(dataset, dict):
        return {}
    raw_mrs = dataset.get("merge_requests")
    if not isinstance(raw_mrs, list) or not raw_mrs:
        return {}

    mrs = _deduplicate_mrs(raw_mrs)
    prepared_by_id: dict[Any, dict[str, Any]] = {}

    for mr in mrs:
        mr_id = mr.get("id")
        project_id = mr.get("project_id")
        author_id = mr.get("author_id")
        files_known = mr.get("files_known")
        raw_files = mr.get("changed_files")

        if mr_id is None or project_id is None or author_id is None:
            continue
        if files_known is False:
            continue
        if not isinstance(raw_files, list):
            continue

        files = {path for path in raw_files if isinstance(path, str) and path}
        if not files:
            continue

        start_dt = _parse_iso_dt(mr.get("created_at"))
        if start_dt is None:
            continue
        if start_dt > as_of_dt:
            continue

        merged_dt = _parse_iso_dt(mr.get("merged_at"))
        closed_dt = _parse_iso_dt(mr.get("closed_at"))

        end_candidates = [dt for dt in (merged_dt, closed_dt) if dt is not None and dt <= as_of_dt]
        end_dt = min(end_candidates) if end_candidates else as_of_dt
        is_open_at_as_of = not end_candidates

        prepared_by_id[mr_id] = {
            "id": mr_id,
            "project_id": project_id,
            "author_id": author_id,
            "start_dt": start_dt,
            "end_dt": end_dt,
            "is_open_at_as_of": is_open_at_as_of,
            "files": files,
        }

    return prepared_by_id


def _build_project_file_index(prepared_by_id: dict[Any, dict[str, Any]]) -> dict[tuple[Any, str], list[Any]]:
    index: dict[tuple[Any, str], list[Any]] = defaultdict(list)
    for mr_id, mr in prepared_by_id.items():
        project_id = mr["project_id"]
        for file_path in mr["files"]:
            index[(project_id, file_path)].append(mr_id)
    return dict(index)


def _iter_overlapping_pairs(prepared_by_id: dict[Any, dict[str, Any]]):
    index = _build_project_file_index(prepared_by_id)
    pair_files: dict[tuple[Any, Any], set[str]] = defaultdict(set)

    for (_project_id, file_path), mr_ids in index.items():
        count = len(mr_ids)
        if count < 2:
            continue
        for i in range(count):
            id_i = mr_ids[i]
            for j in range(i + 1, count):
                id_j = mr_ids[j]
                if id_i == id_j:
                    continue
                mr_a_id, mr_b_id = (id_i, id_j) if id_i < id_j else (id_j, id_i)
                pair_files[(mr_a_id, mr_b_id)].add(file_path)

    for (mr_a_id, mr_b_id), files_set in pair_files.items():
        mr_a = prepared_by_id[mr_a_id]
        mr_b = prepared_by_id[mr_b_id]

        if mr_a["project_id"] != mr_b["project_id"]:
            continue
        if mr_a["author_id"] == mr_b["author_id"]:
            continue

        overlap_start = max(mr_a["start_dt"], mr_b["start_dt"])
        overlap_end = min(mr_a["end_dt"], mr_b["end_dt"])
        if not (overlap_start < overlap_end):
            continue

        yield mr_a, mr_b, sorted(files_set), overlap_start, overlap_end


def find_conflicts(dataset: dict, as_of: str) -> dict:
    as_of_dt = _parse_as_of_dt(as_of)

    prepared_by_id = _prepare_merge_requests(dataset, as_of_dt)
    conflicts: list[dict[str, Any]] = []
    conflicting_mr_ids: set[Any] = set()
    active_count = 0

    for mr_a, mr_b, shared_files, overlap_start, overlap_end in _iter_overlapping_pairs(prepared_by_id):
        is_active = bool(mr_a["is_open_at_as_of"] and mr_b["is_open_at_as_of"])
        if is_active:
            active_count += 1

        overlap_hours = round((overlap_end - overlap_start).total_seconds() / 3600.0, 6)
        overlap_ended_at = None if is_active else _format_iso_utc(overlap_end)

        conflicts.append(
            {
                "mr_a_id": mr_a["id"],
                "mr_b_id": mr_b["id"],
                "actor_a_id": mr_a["author_id"],
                "actor_b_id": mr_b["author_id"],
                "project_id": mr_a["project_id"],
                "shared_files": shared_files,
                "shared_file_count": len(shared_files),
                "overlap_started_at": _format_iso_utc(overlap_start),
                "overlap_ended_at": overlap_ended_at,
                "overlap_hours": overlap_hours,
                "is_active": is_active,
            }
        )
        conflicting_mr_ids.add(mr_a["id"])
        conflicting_mr_ids.add(mr_b["id"])

    conflicts.sort(key=lambda item: (item["mr_a_id"], item["mr_b_id"], item["project_id"]))

    return {
        "conflicts": conflicts,
        "metrics": {
            "total_conflicts": len(conflicts),
            "active_conflicts": active_count,
            "conflicting_mr_count": len(conflicting_mr_ids),
        },
    }