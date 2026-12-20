from __future__ import annotations

import re
from heapq import heappop, heappush
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from modules.analysis_data import normalize_datetime

MAX_CONFLICT_PAIRS = 50_000
ALLOWED_ACTOR_TYPES = {"human", "ai_agent", "unknown"}
_TZ_SUFFIX_RE = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)


def _parse_aware_utc(value: str) -> datetime:
	text = value.strip()
	if "T" not in text and " " not in text:
		raise ValueError(f"Timestamp must include time and timezone: {value!r}")
	if not _TZ_SUFFIX_RE.search(text):
		raise ValueError(f"Timestamp must include timezone information: {value!r}")

	normalized = normalize_datetime(text)
	if not isinstance(normalized, str) or not normalized.strip():
		raise ValueError(f"Invalid normalized timestamp: {normalized!r}")

	dt = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
	if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
		raise ValueError(f"Normalized timestamp lacks timezone: {normalized!r}")
	return dt.astimezone(timezone.utc)


def _parse_as_of_dt(as_of: str) -> datetime:
	if not isinstance(as_of, str) or not as_of.strip():
		raise ValueError("as_of must be a non-empty ISO 8601 timestamp with timezone.")
	return _parse_aware_utc(as_of)


def _format_iso_utc(dt: datetime) -> str:
	return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_optional_dt(value: Any) -> datetime | None:
	if value is None:
		return None
	if isinstance(value, str):
		if not value.strip():
			return None
		return _parse_aware_utc(value)
	raise ValueError(f"Unsupported timestamp value: {value!r}")


def _prepare_merge_requests(dataset: dict[str, Any], as_of_dt: datetime) -> dict[Any, dict[str, Any]]:
	raw_mrs = dataset.get("merge_requests", [])
	if not isinstance(raw_mrs, list):
		return {}

	prepared_by_id: dict[Any, dict[str, Any]] = {}
	for mr in raw_mrs:
		if not isinstance(mr, dict):
			continue
		if mr.get("files_known") is False:
			continue

		author_id = mr.get("author_id")
		if author_id is None:
			continue

		raw_files = mr.get("changed_files")
		if not isinstance(raw_files, list) or not raw_files:
			continue

		files = {f for f in raw_files if isinstance(f, str) and f.strip()}
		if not files:
			continue

		mr_id = mr.get("id")
		project_id = mr.get("project_id")
		if mr_id is None or project_id is None:
			continue

		created_dt = _parse_optional_dt(mr.get("created_at"))
		if created_dt is None:
			continue

		# MR, созданный в момент анализа или позже, на момент as_of ещё не существовал
		if created_dt >= as_of_dt:
			continue

		merged_dt = _parse_optional_dt(mr.get("merged_at"))
		closed_dt = _parse_optional_dt(mr.get("closed_at"))

		# A terminal state without its completion timestamp cannot establish
		# the lifetime of this MR. Never assume that it is still open.
		if ((mr.get("state") == "closed" and closed_dt is None and merged_dt is None)
			or (mr.get("state") == "merged" and merged_dt is None)):
			continue

		closed_candidates = [dt for dt in (merged_dt, closed_dt) if dt is not None]
		earliest_close_dt = min(closed_candidates) if closed_candidates else None

		if earliest_close_dt is not None:
			end_dt = min(earliest_close_dt, as_of_dt)
			is_open_at_as_of = as_of_dt < earliest_close_dt
		else:
			end_dt = as_of_dt
			is_open_at_as_of = True

		if not (created_dt < end_dt):
			continue

		prepared_by_id[mr_id] = {
			"id": mr_id,
			"project_id": project_id,
			"author_id": author_id,
			"start_dt": created_dt,
			"end_dt": end_dt,
			"is_open_at_as_of": is_open_at_as_of,
			"files": files,
		}

	return prepared_by_id


def find_conflicts(dataset: dict[str, Any], as_of: str) -> dict[str, Any]:
	as_of_dt = _parse_as_of_dt(as_of)
	prepared_by_id = _prepare_merge_requests(dataset, as_of_dt)

	file_index: dict[tuple[Any, str], list[Any]] = defaultdict(list)
	for mr_id, mr in prepared_by_id.items():
		project_id = mr["project_id"]
		for file_path in sorted(mr["files"]):
			file_index[(project_id, file_path)].append(mr_id)

	pair_files: dict[tuple[Any, Any], set[str]] = defaultdict(set)
	for (_project_id, file_path), candidate_ids in file_index.items():
		# Sweep each file's timeline. Expired intervals can never overlap a
		# later MR, so do not allocate or compare those pairs.
		active_by_author = defaultdict(set)
		expirations = []
		for mr_id in sorted(candidate_ids, key=lambda i: prepared_by_id[i]["start_dt"]):
			mr = prepared_by_id[mr_id]
			start = mr["start_dt"]
			while expirations and expirations[0][0] <= start:
				_, expired_id = heappop(expirations)
				author = prepared_by_id[expired_id]["author_id"]
				active_by_author[author].remove(expired_id)
				if not active_by_author[author]:
					del active_by_author[author]
			for author, active_ids in active_by_author.items():
				if author == mr["author_id"]:
					continue
				for other_id in active_ids:
					pair_key = (mr_id, other_id) if mr_id <= other_id else (other_id, mr_id)
					if pair_key not in pair_files and len(pair_files) >= MAX_CONFLICT_PAIRS:
						raise ValueError(f"More than {MAX_CONFLICT_PAIRS:,} overlapping MR pairs. Choose a smaller dataset or shorter period.")
					pair_files[pair_key].add(file_path)
			active_by_author[mr["author_id"]].add(mr_id)
			heappush(expirations, (mr["end_dt"], mr_id))

	conflicts: list[dict[str, Any]] = []
	conflicting_mr_ids: set[Any] = set()
	active_count = 0

	for (mr_a_id, mr_b_id), shared_set in pair_files.items():
		mr_a = prepared_by_id[mr_a_id]
		mr_b = prepared_by_id[mr_b_id]

		overlap_start = max(mr_a["start_dt"], mr_b["start_dt"])
		overlap_end = min(mr_a["end_dt"], mr_b["end_dt"])
		if not (overlap_start < overlap_end):
			continue

		shared_files = sorted(shared_set)
		is_active = bool(mr_a["is_open_at_as_of"] and mr_b["is_open_at_as_of"])
		if is_active:
			active_count += 1

		overlap_hours = round((overlap_end - overlap_start).total_seconds() / 3600.0, 6)
		overlap_ended_at = None if is_active else _format_iso_utc(overlap_end)

		conflicts.append(
			{
				"mr_a_id": mr_a_id,
				"mr_b_id": mr_b_id,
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
		conflicting_mr_ids.add(mr_a_id)
		conflicting_mr_ids.add(mr_b_id)

	conflicts.sort(key=lambda item: (item["mr_a_id"], item["mr_b_id"], item["project_id"]))

	return {
		"conflicts": conflicts,
		"metrics": {
			"total_conflicts": len(conflicts),
			"active_conflicts": active_count,
			"conflicting_mr_count": len(conflicting_mr_ids),
		},
	}


def _actor_profile(user: dict[str, Any] | None) -> tuple[str | None, str, str | None]:
	if not isinstance(user, dict):
		return None, "unknown", None

	raw_name = user.get("name")
	name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None

	raw_type = user.get("actor_type")
	actor_type = raw_type if isinstance(raw_type, str) and raw_type in ALLOWED_ACTOR_TYPES else "unknown"

	raw_role = user.get("role")
	role = raw_role.strip() if isinstance(raw_role, str) and raw_role.strip() else None

	return name, actor_type, role


def summarize_actor_conflicts(dataset: dict[str, Any], conflict_result: dict[str, Any]) -> dict[str, Any]:
	users_by_id: dict[Any, dict[str, Any]] = {}
	raw_users = dataset.get("users", [])
	if isinstance(raw_users, list):
		for user in raw_users:
			if isinstance(user, dict) and user.get("id") is not None:
				users_by_id[user["id"]] = user

	raw_conflicts = conflict_result.get("conflicts", [])
	if not isinstance(raw_conflicts, list) or not raw_conflicts:
		return {
			"actor_pairs": [],
			"metrics": {
				"total_actor_pairs": 0,
				"active_actor_pairs": 0,
				"actors_in_conflicts": 0,
				"actors_in_active_conflicts": 0,
			},
		}

	grouped: dict[tuple[Any, Any], dict[str, Any]] = {}
	actors_in_conflicts: set[Any] = set()
	actors_in_active: set[Any] = set()

	for conflict in raw_conflicts:
		a_id = conflict["actor_a_id"]
		b_id = conflict["actor_b_id"]
		if a_id == b_id:
			continue

		pair_key = (a_id, b_id) if a_id <= b_id else (b_id, a_id)
		actor_1, actor_2 = pair_key

		actors_in_conflicts.add(actor_1)
		actors_in_conflicts.add(actor_2)

		is_active = bool(conflict.get("is_active"))
		if is_active:
			actors_in_active.add(actor_1)
			actors_in_active.add(actor_2)

		entry = grouped.get(pair_key)
		if entry is None:
			name_1, type_1, role_1 = _actor_profile(users_by_id.get(actor_1))
			name_2, type_2, role_2 = _actor_profile(users_by_id.get(actor_2))
			entry = {
				"actor_a_id": actor_1,
				"actor_b_id": actor_2,
				"actor_a_name": name_1,
				"actor_b_name": name_2,
				"actor_a_type": type_1,
				"actor_b_type": type_2,
				"actor_a_role": role_1,
				"actor_b_role": role_2,
				"total_conflicts": 0,
				"active_conflicts": 0,
				"resolved_conflicts": 0,
				"max_overlap_hours": None,
				"max_active_overlap_hours": None,
				"_projects": set(),
				"_mr_pairs": [],
				"_shared_files": set(),
			}
			grouped[pair_key] = entry

		entry["total_conflicts"] += 1
		if is_active:
			entry["active_conflicts"] += 1
		else:
			entry["resolved_conflicts"] += 1

		hours = float(conflict.get("overlap_hours", 0.0))
		if entry["max_overlap_hours"] is None or hours > entry["max_overlap_hours"]:
			entry["max_overlap_hours"] = hours

		if is_active and (entry["max_active_overlap_hours"] is None or hours > entry["max_active_overlap_hours"]):
			entry["max_active_overlap_hours"] = hours

		project_id = conflict.get("project_id")
		if project_id is not None:
			entry["_projects"].add(project_id)
			for fp in conflict.get("shared_files", []):
				entry["_shared_files"].add((project_id, fp))

		entry["_mr_pairs"].append(
			{
				"mr_a_id": conflict["mr_a_id"],
				"mr_b_id": conflict["mr_b_id"],
			}
		)

	actor_pairs: list[dict[str, Any]] = []
	for entry in grouped.values():
		mr_pairs_sorted = sorted(entry["_mr_pairs"], key=lambda p: (p["mr_a_id"], p["mr_b_id"]))
		shared_files_sorted = [
			{"project_id": proj_id, "file_path": fp}
			for proj_id, fp in sorted(entry["_shared_files"], key=lambda item: (item[0], item[1]))
		]
		actor_pairs.append(
			{
				"actor_a_id": entry["actor_a_id"],
				"actor_b_id": entry["actor_b_id"],
				"actor_a_name": entry["actor_a_name"],
				"actor_b_name": entry["actor_b_name"],
				"actor_a_type": entry["actor_a_type"],
				"actor_b_type": entry["actor_b_type"],
				"actor_a_role": entry["actor_a_role"],
				"actor_b_role": entry["actor_b_role"],
				"total_conflicts": entry["total_conflicts"],
				"active_conflicts": entry["active_conflicts"],
				"resolved_conflicts": entry["resolved_conflicts"],
				"max_overlap_hours": entry["max_overlap_hours"],
				"max_active_overlap_hours": entry["max_active_overlap_hours"],
				"project_ids": sorted(entry["_projects"]),
				"mr_pairs": mr_pairs_sorted,
				"shared_files": shared_files_sorted,
			}
		)

	actor_pairs.sort(
		key=lambda item: (
			-item["active_conflicts"],
			-item["total_conflicts"],
			item["actor_a_id"],
			item["actor_b_id"],
		)
	)

	active_pairs_count = sum(1 for item in actor_pairs if item["active_conflicts"] > 0)

	return {
		"actor_pairs": actor_pairs,
		"metrics": {
			"total_actor_pairs": len(actor_pairs),
			"active_actor_pairs": active_pairs_count,
			"actors_in_conflicts": len(actors_in_conflicts),
			"actors_in_active_conflicts": len(actors_in_active),
		},
	}
