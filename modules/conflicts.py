from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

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


def find_conflicts(data, as_of):
    """См. docs/CONTRACT.md и ТЗ участника."""
    raise NotImplementedError("Модуль ещё не реализован")