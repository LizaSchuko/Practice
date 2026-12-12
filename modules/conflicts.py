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
    
def _build_users_index(dataset: Any) -> dict[Any, dict[str, Any]]:
    users_by_id: dict[Any, dict[str, Any]] = {}
    if not isinstance(dataset, dict):
        return users_by_id
    raw_users = dataset.get("users")
    if not isinstance(raw_users, list):
        return users_by_id
    for user in raw_users:
        if not isinstance(user, dict):
            continue
        user_id = user.get("id")
        if user_id is None or user_id in users_by_id:
            continue
        users_by_id[user_id] = user
    return users_by_id


def _actor_profile(users_by_id: dict[Any, dict[str, Any]], actor_id: Any) -> dict[str, Any]:
    user = users_by_id.get(actor_id)
    if not isinstance(user, dict):
        return {
            "name": None,
            "actor_type": "unknown",
            "role": None,
        }
    name = user.get("name")
    role = user.get("role")
    raw_type = user.get("actor_type")
    actor_type = raw_type if isinstance(raw_type, str) and raw_type.strip() else "unknown"
    return {
        "name": name if isinstance(name, str) and name.strip() else None,
        "actor_type": actor_type,
        "role": role if isinstance(role, str) and role.strip() else None,
    }


def summarize_actor_conflicts(dataset: dict, conflict_result: dict) -> dict:
    users_by_id = _build_users_index(dataset)
    raw_conflicts = conflict_result.get("conflicts") if isinstance(conflict_result, dict) else []
    if not isinstance(raw_conflicts, list):
        raw_conflicts = []

    grouped: dict[tuple[Any, Any], dict[str, Any]] = {}

    for item in raw_conflicts:
        if not isinstance(item, dict):
            continue
        actor_1 = item.get("actor_a_id")
        actor_2 = item.get("actor_b_id")
        if actor_1 is None or actor_2 is None or actor_1 == actor_2:
            continue

        mr_a_id = item.get("mr_a_id")
        mr_b_id = item.get("mr_b_id")
        if actor_1 <= actor_2:
            pair_key = (actor_1, actor_2)
            pair_mr_a, pair_mr_b = mr_a_id, mr_b_id
        else:
            pair_key = (actor_2, actor_1)
            pair_mr_a, pair_mr_b = mr_b_id, mr_a_id

        entry = grouped.get(pair_key)
        if entry is None:
            entry = {
                "total_conflicts": 0,
                "active_conflicts": 0,
                "resolved_conflicts": 0,
                "max_overlap_hours": None,
                "max_active_overlap_hours": None,
                "project_ids": set(),
                "mr_pairs": [],
                "mr_pairs_seen": set(),
                "shared_files_set": set(),
            }
            grouped[pair_key] = entry

        is_active = bool(item.get("is_active"))
        overlap_hours = item.get("overlap_hours")

        entry["total_conflicts"] += 1
        if is_active:
            entry["active_conflicts"] += 1
        else:
            entry["resolved_conflicts"] += 1

        if isinstance(overlap_hours, (int, float)):
            hours_val = float(overlap_hours)
            if entry["max_overlap_hours"] is None or hours_val > entry["max_overlap_hours"]:
                entry["max_overlap_hours"] = hours_val
            if is_active and (
                entry["max_active_overlap_hours"] is None or hours_val > entry["max_active_overlap_hours"]
            ):
                entry["max_active_overlap_hours"] = hours_val

        project_id = item.get("project_id")
        if project_id is not None:
            entry["project_ids"].add(project_id)

        mr_pair_key = (pair_mr_a, pair_mr_b)
        if mr_pair_key not in entry["mr_pairs_seen"]:
            entry["mr_pairs_seen"].add(mr_pair_key)
            entry["mr_pairs"].append({"mr_a_id": pair_mr_a, "mr_b_id": pair_mr_b})

        shared_files = item.get("shared_files")
        if isinstance(shared_files, list) and project_id is not None:
            for file_path in shared_files:
                if isinstance(file_path, str) and file_path:
                    entry["shared_files_set"].add((project_id, file_path))

    sorted_keys = sorted(
        grouped.keys(),
        key=lambda key: (
            -grouped[key]["active_conflicts"],
            -grouped[key]["total_conflicts"],
            key[0],
            key[1],
        ),
    )

    actor_pairs: list[dict[str, Any]] = []
    actors_in_conflicts: set[Any] = set()
    actors_in_active_conflicts: set[Any] = set()
    active_actor_pairs_count = 0

    for actor_a_id, actor_b_id in sorted_keys:
        data = grouped[(actor_a_id, actor_b_id)]
        prof_a = _actor_profile(users_by_id, actor_a_id)
        prof_b = _actor_profile(users_by_id, actor_b_id)

        actors_in_conflicts.add(actor_a_id)
        actors_in_conflicts.add(actor_b_id)
        if data["active_conflicts"] > 0:
            active_actor_pairs_count += 1
            actors_in_active_conflicts.add(actor_a_id)
            actors_in_active_conflicts.add(actor_b_id)

        sorted_mr_pairs = sorted(
            data["mr_pairs"],
            key=lambda p: (
                p["mr_a_id"] is None,
                p["mr_a_id"],
                p["mr_b_id"] is None,
                p["mr_b_id"],
            ),
        )
        sorted_shared_files = [
            {"project_id": proj_id, "file_path": file_path}
            for proj_id, file_path in sorted(
                data["shared_files_set"],
                key=lambda sf: (sf[0], sf[1]),
            )
        ]

        actor_pairs.append(
            {
                "actor_a_id": actor_a_id,
                "actor_b_id": actor_b_id,
                "actor_a_name": prof_a["name"],
                "actor_b_name": prof_b["name"],
                "actor_a_type": prof_a["actor_type"],
                "actor_b_type": prof_b["actor_type"],
                "actor_a_role": prof_a["role"],
                "actor_b_role": prof_b["role"],
                "total_conflicts": data["total_conflicts"],
                "active_conflicts": data["active_conflicts"],
                "resolved_conflicts": data["resolved_conflicts"],
                "max_overlap_hours": data["max_overlap_hours"],
                "max_active_overlap_hours": data["max_active_overlap_hours"],
                "project_ids": sorted(data["project_ids"]),
                "mr_pairs": sorted_mr_pairs,
                "shared_files": sorted_shared_files,
            }
        )

    return {
        "actor_pairs": actor_pairs,
        "metrics": {
            "total_actor_pairs": len(actor_pairs),
            "active_actor_pairs": active_actor_pairs_count,
            "actors_in_conflicts": len(actors_in_conflicts),
            "actors_in_active_conflicts": len(actors_in_active_conflicts),
        },
    }