from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from itertools import combinations

DEFAULT_AS_OF = "2026-05-01T00:00:00Z"


def _parse_iso_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_iso_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_author_id(mr: dict[str, Any]) -> Any:
    if "author_id" in mr and mr["author_id"] is not None:
        return mr["author_id"]
    author = mr.get("author")
    if isinstance(author, dict) and author.get("id") is not None:
        return author.get("id")
    return None


def _build_diffs_by_iid(diffs: Any) -> dict[Any, set[str]]:
    by_iid: dict[Any, set[str]] = defaultdict(set)
    if not isinstance(diffs, list):
        return {}
    for item in diffs:
        if not isinstance(item, dict):
            continue
        iid = item.get("mr_iid")
        file_path = item.get("file_path")
        if iid is not None and isinstance(file_path, str) and file_path:
            by_iid[iid].add(file_path)
    return dict(by_iid)


def _extract_files(mr: dict[str, Any], diffs_by_iid: dict[Any, set[str]]) -> set[str]:
    raw_files = mr.get("changed_files")
    if raw_files is None:
        raw_files = mr.get("files")
    if isinstance(raw_files, list):
        files = {path for path in raw_files if isinstance(path, str) and path}
        if files:
            return files

    iid = mr.get("iid")
    if iid is not None and iid in diffs_by_iid:
        return set(diffs_by_iid[iid])
    return set()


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

def _prepare_merge_requests(data: Any, as_of_dt: datetime) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    raw_mrs = data.get("merge_requests")
    if not isinstance(raw_mrs, list) or not raw_mrs:
        return []

    diffs_by_iid = _build_diffs_by_iid(data.get("diffs"))
    mrs = _deduplicate_mrs(raw_mrs)
    prepared: list[dict[str, Any]] = []

    for mr in mrs:
        mr_id = mr.get("id")
        project_id = mr.get("project_id")
        author_id = _extract_author_id(mr)
        start_dt = _parse_iso_dt(mr.get("created_at"))
        merged_dt = _parse_iso_dt(mr.get("merged_at"))
        closed_dt = _parse_iso_dt(mr.get("closed_at"))
        files = _extract_files(mr, diffs_by_iid)

        if mr_id is None or project_id is None or author_id is None or start_dt is None:
            continue
        if not files:
            continue
        if start_dt > as_of_dt:
            continue

        end_candidates = [dt for dt in (merged_dt, closed_dt) if dt is not None and dt <= as_of_dt]
        end_dt = min(end_candidates) if end_candidates else as_of_dt
        is_open_at_as_of = not end_candidates

        prepared.append(
            {
                "id": mr_id,
                "project_id": project_id,
                "author_id": author_id,
                "start_dt": start_dt,
                "end_dt": end_dt,
                "is_open_at_as_of": is_open_at_as_of,
                "files": files,
            }
        )

    return prepared


def _iter_overlapping_pairs(prepared_mrs: list[dict[str, Any]]):
    for first, second in combinations(prepared_mrs, 2):
        if first["project_id"] != second["project_id"]:
            continue
        if first["author_id"] == second["author_id"]:
            continue

        shared_files = sorted(first["files"] & second["files"])
        if not shared_files:
            continue

        overlap_start = max(first["start_dt"], second["start_dt"])
        overlap_end = min(first["end_dt"], second["end_dt"])
        if not (overlap_start < overlap_end):
            continue

        if first["id"] <= second["id"]:
            mr_a, mr_b = first, second
        else:
            mr_a, mr_b = second, first

        yield mr_a, mr_b, shared_files, overlap_start, overlap_end
        
def find_conflicts(data, as_of):
    """См. docs/CONTRACT.md и ТЗ участника."""
    raise NotImplementedError("Модуль ещё не реализован")