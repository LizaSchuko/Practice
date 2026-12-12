from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Any

from modules.analysis_data import read_analysis_dataset
from modules.conflicts import _format_iso_utc, _parse_as_of_dt, _prepare_merge_requests, find_conflicts

BASE_SYNTH_DT = datetime(2026, 3, 1, 0, 0, 0, tzinfo=timezone.utc)
STEP_DELTA = timedelta(minutes=15)


def synthetic_as_of(mr_count: int) -> str:
	end_dt = BASE_SYNTH_DT + STEP_DELTA * mr_count + timedelta(hours=240)
	return end_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def brute_force_find_conflicts(dataset: dict[str, Any], as_of: str) -> dict[str, Any]:
	as_of_dt = _parse_as_of_dt(as_of)
	prepared_by_id = _prepare_merge_requests(dataset, as_of_dt)
	mrs = list(prepared_by_id.values())

	conflicts: list[dict[str, Any]] = []
	conflicting_mr_ids: set[Any] = set()
	active_count = 0

	n = len(mrs)
	for i in range(n):
		first = mrs[i]
		for j in range(i + 1, n):
			second = mrs[j]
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


def make_synthetic_dataset(mr_count: int, mode: str) -> dict[str, Any]:
	mrs: list[dict[str, Any]] = []

	if mode == "sparse":
		projects_count = max(1, mr_count // 25)
		for idx in range(mr_count):
			mr_id = 10000 + idx
			project_id = 1 + (idx % projects_count)
			in_proj_idx = idx // projects_count
			pair_idx = in_proj_idx // 2
			slot = in_proj_idx % 2
			start = BASE_SYNTH_DT + STEP_DELTA * idx

			if pair_idx % 8 == 0:
				# Небольшая доля пар в одном проекте с разными авторами, общим файлом и пересечением
				author_id = 100 + pair_idx * 10 + slot
				first_file = f"proj_{project_id}/spot_{pair_idx}.py"
				if slot == 0:
					start = start + timedelta(hours=1)
					end = start + timedelta(hours=3)
				else:
					start = start + timedelta(hours=1, minutes=30)
					end = start + timedelta(hours=3)
			else:
				author_id = 1 + (idx % 50)
				first_file = f"proj_{project_id}/unique_{idx}.py"
				end = start + timedelta(minutes=10)

			second_file = f"proj_{project_id}/extra_{idx}.py"
			mrs.append(
				{
					"id": mr_id,
					"iid": idx + 1,
					"project_id": project_id,
					"author_id": author_id,
					"actor_type": "human",
					"created_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
					"merged_at": end.strftime("%Y-%m-%dT%H:%M:%SZ") if idx % 3 != 0 else None,
					"closed_at": None,
					"changed_files": [first_file, second_file],
					"files_known": True,
				}
			)
	elif mode == "hot_files":
		projects_count = 4
		hot_pool_size = 8
		for idx in range(mr_count):
			mr_id = 20000 + idx
			project_id = 1 + (idx % projects_count)
			author_id = 1 + (idx % 20)
			start = BASE_SYNTH_DT + timedelta(hours=idx % 48)
			end = start + timedelta(hours=120)
			hot_file = f"shared/hot_{idx % hot_pool_size}.py"
			own_file = f"src/item_{idx}.py"
			mrs.append(
				{
					"id": mr_id,
					"iid": idx + 1,
					"project_id": project_id,
					"author_id": author_id,
					"actor_type": "human",
					"created_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
					"merged_at": end.strftime("%Y-%m-%dT%H:%M:%SZ") if idx % 4 == 0 else None,
					"closed_at": None,
					"changed_files": [hot_file, own_file],
					"files_known": True,
				}
			)
	else:
		raise ValueError(f"Unknown synthetic mode: {mode!r}")

	return {"users": [], "merge_requests": mrs}


def _measure_pair(dataset: dict[str, Any], as_of: str, repeats: int = 3) -> tuple[float, float, bool]:
	expected = brute_force_find_conflicts(dataset, as_of)
	actual = find_conflicts(dataset, as_of)
	exact_match = actual == expected

	bf_times: list[float] = []
	opt_times: list[float] = []
	for _ in range(repeats):
		t0 = perf_counter()
		brute_force_find_conflicts(dataset, as_of)
		bf_times.append(perf_counter() - t0)

		t1 = perf_counter()
		find_conflicts(dataset, as_of)
		opt_times.append(perf_counter() - t1)

	return min(bf_times), min(opt_times), exact_match


def run_benchmarks(as_of: str = "2026-05-01T00:00:00Z") -> None:
	full_dataset = read_analysis_dataset()
	full_mrs = full_dataset.get("merge_requests", [])
	base_240 = {"users": full_dataset.get("users", []), "merge_requests": full_mrs[:240]}

	scenarios: list[tuple[str, int, str, dict[str, Any]]] = [
		("full_240", len(base_240["merge_requests"]), as_of, base_240),
		("sparse_500", 500, synthetic_as_of(500), make_synthetic_dataset(500, "sparse")),
		("hot_500", 500, synthetic_as_of(500), make_synthetic_dataset(500, "hot_files")),
		("sparse_1000", 1000, synthetic_as_of(1000), make_synthetic_dataset(1000, "sparse")),
		("hot_1000", 1000, synthetic_as_of(1000), make_synthetic_dataset(1000, "hot_files")),
		("sparse_5000", 5000, synthetic_as_of(5000), make_synthetic_dataset(5000, "sparse")),
		("hot_5000", 5000, synthetic_as_of(5000), make_synthetic_dataset(5000, "hot_files")),
	]

	print(f"{'Сценарий':<14} | {'MR':>5} | {'Полный (мс)':>12} | {'Индекс (мс)':>12} | {'Ускорение':>10} | {'Совпадение':>10}")
	print("-" * 78)

	for label, count, eff_as_of, ds in scenarios:
		bf_s, opt_s, matched = _measure_pair(ds, eff_as_of)
		bf_ms = bf_s * 1000.0
		opt_ms = opt_s * 1000.0
		speedup = (bf_s / opt_s) if opt_s > 0 else float("inf")
		print(f"{label:<14} | {count:>5} | {bf_ms:>12.3f} | {opt_ms:>12.3f} | {speedup:>9.2f}x | {str(matched):>10}")


def main() -> None:
	parser = argparse.ArgumentParser(description="Benchmark MR conflict detection algorithms.")
	parser.add_argument("--as-of", default="2026-05-01T00:00:00Z", help="ISO 8601 UTC timestamp")
	args = parser.parse_args()
	run_benchmarks(as_of=args.as_of)


if __name__ == "__main__":
	main()