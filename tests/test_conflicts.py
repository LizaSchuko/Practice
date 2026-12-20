from __future__ import annotations

import copy
import json

import pytest

from modules.analysis_data import read_analysis_dataset
from modules.conflicts import (
	_format_iso_utc,
	_parse_as_of_dt,
	_prepare_merge_requests,
	find_conflicts,
	summarize_actor_conflicts,
)

AS_OF = "2026-05-01T00:00:00Z"


def _mr(
	mr_id: int,
	*,
	project_id: int = 10,
	author_id: int | None = 100,
	actor_type: str | None = "human",
	created_at: str = "2026-04-01T00:00:00Z",
	merged_at: str | None = None,
	closed_at: str | None = None,
	changed_files: list[str] | None = None,
	files_known: bool = True,
	extra: dict | None = None,
) -> dict:
	item = {
		"id": mr_id,
		"iid": mr_id,
		"project_id": project_id,
		"author_id": author_id,
		"actor_type": actor_type,
		"created_at": created_at,
		"merged_at": merged_at,
		"closed_at": closed_at,
		"changed_files": ["src/a.py"] if changed_files is None else changed_files,
		"files_known": files_known,
	}
	if extra:
		item.update(extra)
	return item


def _brute_force_conflicts(dataset: dict, as_of: str) -> dict:
	as_of_dt = _parse_as_of_dt(as_of)
	mrs = list(_prepare_merge_requests(dataset, as_of_dt).values())
	conflicts = []
	active_count = 0
	conflicting_mr_ids = set()

	n = len(mrs)
	for i in range(n):
		first = mrs[i]
		for j in range(i + 1, n):
			second = mrs[j]
			if first["project_id"] != second["project_id"] or first["author_id"] == second["author_id"]:
				continue
			shared = sorted(first["files"] & second["files"])
			if not shared:
				continue
			start = max(first["start_dt"], second["start_dt"])
			end = min(first["end_dt"], second["end_dt"])
			if not (start < end):
				continue
			mr_a, mr_b = (first, second) if first["id"] <= second["id"] else (second, first)
			is_active = bool(mr_a["is_open_at_as_of"] and mr_b["is_open_at_as_of"])
			if is_active:
				active_count += 1
			conflicts.append(
				{
					"mr_a_id": mr_a["id"],
					"mr_b_id": mr_b["id"],
					"actor_a_id": mr_a["author_id"],
					"actor_b_id": mr_b["author_id"],
					"project_id": mr_a["project_id"],
					"shared_files": shared,
					"shared_file_count": len(shared),
					"overlap_started_at": _format_iso_utc(start),
					"overlap_ended_at": None if is_active else _format_iso_utc(end),
					"overlap_hours": round((end - start).total_seconds() / 3600.0, 6),
					"is_active": is_active,
				}
			)
			conflicting_mr_ids.update((mr_a["id"], mr_b["id"]))

	conflicts.sort(key=lambda item: (item["mr_a_id"], item["mr_b_id"], item["project_id"]))
	return {
		"conflicts": conflicts,
		"metrics": {
			"total_conflicts": len(conflicts),
			"active_conflicts": active_count,
			"conflicting_mr_count": len(conflicting_mr_ids),
		},
	}


def test_overlapping_mr_same_project_different_authors_active_and_actors():
	dataset = {
		"merge_requests": [
			_mr(20, project_id=10, author_id=202, created_at="2026-04-05T00:00:00Z", changed_files=["src/a.py"]),
			_mr(10, project_id=10, author_id=101, created_at="2026-04-01T00:00:00Z", changed_files=["src/a.py"]),
		]
	}

	result = find_conflicts(dataset, AS_OF)
	assert result["metrics"] == {
		"total_conflicts": 1,
		"active_conflicts": 1,
		"conflicting_mr_count": 2,
	}
	assert len(result["conflicts"]) == 1
	conflict = result["conflicts"][0]
	assert conflict["mr_a_id"] == 10
	assert conflict["mr_b_id"] == 20
	assert conflict["actor_a_id"] == 101
	assert conflict["actor_b_id"] == 202
	assert conflict["project_id"] == 10
	assert conflict["shared_files"] == ["src/a.py"]
	assert conflict["shared_file_count"] == 1
	assert conflict["overlap_started_at"] == "2026-04-05T00:00:00Z"
	assert conflict["overlap_ended_at"] is None
	assert conflict["overlap_hours"] == pytest.approx(624.0)
	assert conflict["is_active"] is True


def test_no_shared_files_different_projects_and_same_author():
	dataset = {
		"merge_requests": [
			_mr(1, project_id=10, author_id=100, changed_files=["src/a.py"]),
			_mr(2, project_id=10, author_id=200, changed_files=["src/b.py", "a.py"]),
			_mr(3, project_id=20, author_id=300, changed_files=["src/a.py"]),
			_mr(4, project_id=10, author_id=100, changed_files=["src/a.py"]),
		]
	}

	result = find_conflicts(dataset, AS_OF)
	assert result["conflicts"] == []
	assert result["metrics"] == {
		"total_conflicts": 0,
		"active_conflicts": 0,
		"conflicting_mr_count": 0,
	}


@pytest.mark.parametrize(
	"bad_as_of",
	[
		None,
		"",
		"   ",
		"not-a-date",
		"2026-05-01T00:00:00",
		"2026-05-01",
	],
)
def test_invalid_or_naive_as_of_raises_value_error(bad_as_of):
	dataset = {"merge_requests": [_mr(1, author_id=100), _mr(2, author_id=200)]}
	with pytest.raises(ValueError):
		find_conflicts(dataset, bad_as_of)  # type: ignore[arg-type]


def test_time_boundaries_after_as_of_exact_end_touching_and_fractional_hours():
	dataset = {
		"merge_requests": [
			_mr(1, author_id=100, created_at="2026-04-01T00:00:00Z", merged_at="2026-04-05T00:00:00Z"),
			_mr(2, author_id=200, created_at="2026-04-05T00:00:00Z"),
			_mr(
				3,
				author_id=300,
				created_at="2026-04-10T00:00:00Z",
				merged_at="2026-05-10T00:00:00Z",
				closed_at="2026-05-15T00:00:00Z",
			),
			_mr(
				4,
				author_id=400,
				created_at="2026-04-12T00:00:00Z",
				closed_at="2026-05-05T00:00:00Z",
			),
			_mr(
				5,
				author_id=500,
				created_at="2026-04-20T00:00:00Z",
				merged_at="2026-05-01T00:00:00Z",
			),
			_mr(
				6,
				project_id=20,
				author_id=600,
				created_at="2026-04-01T00:00:00Z",
				merged_at="2026-04-01T02:00:00Z",
			),
			_mr(
				7,
				project_id=20,
				author_id=700,
				created_at="2026-04-01T00:30:00Z",
				merged_at="2026-04-01T03:00:00Z",
			),
			_mr(
				8,
				project_id=30,
				author_id=800,
				created_at="2026-04-10T00:00:00Z",
				merged_at="2026-04-05T00:00:00Z",
			),
			_mr(
				9,
				project_id=30,
				author_id=900,
				created_at="2026-04-01T00:00:00Z",
			),
		]
	}

	result = find_conflicts(dataset, AS_OF)
	by_pair = {(c["mr_a_id"], c["mr_b_id"]): c for c in result["conflicts"]}

	assert (1, 2) not in by_pair
	assert (8, 9) not in by_pair

	c_3_4 = by_pair[(3, 4)]
	assert c_3_4["is_active"] is True
	assert c_3_4["overlap_started_at"] == "2026-04-12T00:00:00Z"
	assert c_3_4["overlap_ended_at"] is None
	assert c_3_4["overlap_hours"] == pytest.approx(456.0)

	c_3_5 = by_pair[(3, 5)]
	assert c_3_5["is_active"] is False
	assert c_3_5["overlap_ended_at"] == "2026-05-01T00:00:00Z"
	assert c_3_5["overlap_hours"] == pytest.approx(264.0)

	c_6_7 = by_pair[(6, 7)]
	assert c_6_7["is_active"] is False
	assert c_6_7["overlap_started_at"] == "2026-04-01T00:30:00Z"
	assert c_6_7["overlap_ended_at"] == "2026-04-01T02:00:00Z"
	assert c_6_7["overlap_hours"] == pytest.approx(1.5)


def test_historical_as_of_created_after_closed_after_and_exact_hours():
	dataset = {
		"merge_requests": [
			# Созданы 1 апреля, смержены 10 апреля:
			# - к 3 апреля: пересечение с 1 по 3 апреля = 48.0 ч, активно на 3 апреля
			# - к 30 марта: ещё не созданы -> конфликта нет
			_mr(
				1,
				project_id=10,
				author_id=101,
				created_at="2026-04-01T00:00:00Z",
				merged_at="2026-04-10T00:00:00Z",
				changed_files=["src/hist.py"],
			),
			_mr(
				2,
				project_id=10,
				author_id=102,
				created_at="2026-04-01T00:00:00Z",
				merged_at="2026-04-10T00:00:00Z",
				changed_files=["src/hist.py"],
			),
			# Созданы после as_of (2026-04-03), но имеют даты завершения -> должны исключаться
			_mr(
				3,
				project_id=20,
				author_id=201,
				created_at="2026-04-05T00:00:00Z",
				merged_at="2026-04-08T00:00:00Z",
				changed_files=["src/future.py"],
			),
			_mr(
				4,
				project_id=20,
				author_id=202,
				created_at="2026-04-06T00:00:00Z",
				closed_at="2026-04-09T00:00:00Z",
				changed_files=["src/future.py"],
			),
		]
	}

	on_march_30 = find_conflicts(dataset, "2026-03-30T00:00:00Z")
	assert on_march_30["conflicts"] == []
	assert on_march_30["metrics"]["total_conflicts"] == 0

	on_april_3 = find_conflicts(dataset, "2026-04-03T00:00:00Z")
	assert on_april_3["metrics"] == {
		"total_conflicts": 1,
		"active_conflicts": 1,
		"conflicting_mr_count": 2,
	}
	c = on_april_3["conflicts"][0]
	assert (c["mr_a_id"], c["mr_b_id"]) == (1, 2)
	assert c["overlap_started_at"] == "2026-04-01T00:00:00Z"
	assert c["overlap_ended_at"] is None
	assert c["overlap_hours"] == pytest.approx(48.0)
	assert c["is_active"] is True


def test_normalized_fields_unknown_actor_and_ignored_raw_diffs():
	dataset = {
		"diffs": [
			{"mr_iid": 1, "file_path": "src/a.py"},
			{"mr_iid": 2, "file_path": "src/a.py"},
		],
		"merge_requests": [
			_mr(1, project_id=10, author_id=111, actor_type="unknown", changed_files=["src/shared.py"]),
			_mr(2, project_id=10, author_id=222, actor_type="human", changed_files=["src/shared.py"]),
			_mr(
				3,
				project_id=20,
				author_id=333,
				changed_files=[],
				files_known=True,
				extra={"iid": 1, "files": ["src/a.py"], "author": {"id": 999}},
			),
			_mr(4, project_id=10, author_id=444, changed_files=["src/shared.py"], files_known=False),
			_mr(5, project_id=10, author_id=555, changed_files=[], files_known=True),
			_mr(6, project_id=10, author_id=None, changed_files=["src/shared.py"], extra={"author": {"id": 666}}),
		],
	}

	result = find_conflicts(dataset, AS_OF)
	assert [(c["mr_a_id"], c["mr_b_id"]) for c in result["conflicts"]] == [(1, 2)]
	assert result["conflicts"][0]["actor_a_id"] == 111
	assert result["conflicts"][0]["actor_b_id"] == 222


def test_multiple_shared_files_deduplication_immutability_reproducibility_and_json():
	dataset = {
		"merge_requests": [
			_mr(2, author_id=20, changed_files=["src/b.py", "src/a.py", "src/c.py"]),
			_mr(2, author_id=20, changed_files=["src/b.py", "src/a.py", "src/c.py"]),
			_mr(1, author_id=10, changed_files=["src/c.py", "src/a.py"]),
		]
	}
	snapshot = copy.deepcopy(dataset)

	first = find_conflicts(dataset, AS_OF)
	second = find_conflicts(dataset, AS_OF)

	assert dataset == snapshot
	assert first == second
	assert len(first["conflicts"]) == 1
	assert first["conflicts"][0]["shared_files"] == ["src/a.py", "src/c.py"]
	assert first["conflicts"][0]["shared_file_count"] == 2
	assert first["metrics"]["total_conflicts"] == 1
	assert json.loads(json.dumps(first)) == first


def test_full_dataset_reference_metrics():
	dataset = read_analysis_dataset()
	result = find_conflicts(dataset, "2026-05-01T00:00:00Z")

	assert result["metrics"] == {
		"total_conflicts": 225,
		"active_conflicts": 49,
		"conflicting_mr_count": 160,
	}


def test_actor_conflicts_grouping_order_durations_and_missing_fields():
	dataset = {
		"users": [
			{"id": 1, "name": "Иван Петров", "actor_type": "human", "role": "Product Owner"},
			{"id": 10, "name": "AI Frontend", "actor_type": "ai_agent", "role": "Frontend"},
			{"id": 20, "name": "", "actor_type": "weird_type", "role": None},
		],
		"merge_requests": [
			_mr(5001, project_id=101, author_id=1, created_at="2026-04-01T00:00:00Z", changed_files=["src/auth.py"]),
			_mr(5002, project_id=101, author_id=10, created_at="2026-04-02T00:00:00Z", changed_files=["src/auth.py"]),
			_mr(5010, project_id=102, author_id=10, created_at="2026-04-05T00:00:00Z", changed_files=["web/app.tsx"]),
			_mr(5015, project_id=102, author_id=1, created_at="2026-04-08T00:00:00Z", changed_files=["web/app.tsx"]),
			_mr(
				5020,
				project_id=101,
				author_id=1,
				created_at="2026-03-01T00:00:00Z",
				merged_at="2026-03-05T00:00:00Z",
				changed_files=["src/auth.py"],
			),
			_mr(
				5025,
				project_id=101,
				author_id=10,
				created_at="2026-03-01T00:00:00Z",
				merged_at="2026-03-05T00:00:00Z",
				changed_files=["src/auth.py"],
			),
			_mr(
				6001,
				project_id=103,
				author_id=20,
				created_at="2026-03-10T00:00:00Z",
				merged_at="2026-03-12T00:00:00Z",
				changed_files=["api/main.py"],
			),
			_mr(
				6002,
				project_id=103,
				author_id=30,
				created_at="2026-03-10T00:00:00Z",
				merged_at="2026-03-11T00:00:00Z",
				changed_files=["api/main.py"],
			),
		],
	}

	dataset_snap = copy.deepcopy(dataset)
	conflicts = find_conflicts(dataset, "2026-04-11T00:00:00Z")
	conflicts_snap = copy.deepcopy(conflicts)

	summary = summarize_actor_conflicts(dataset, conflicts)

	assert dataset == dataset_snap
	assert conflicts == conflicts_snap
	assert summary["metrics"] == {
		"total_actor_pairs": 2,
		"active_actor_pairs": 1,
		"actors_in_conflicts": 4,
		"actors_in_active_conflicts": 2,
	}

	pair_1_10 = summary["actor_pairs"][0]
	assert pair_1_10["actor_a_id"] == 1
	assert pair_1_10["actor_b_id"] == 10
	assert pair_1_10["actor_a_name"] == "Иван Петров"
	assert pair_1_10["actor_b_name"] == "AI Frontend"
	assert pair_1_10["total_conflicts"] == 3
	assert pair_1_10["active_conflicts"] == 2
	assert pair_1_10["resolved_conflicts"] == 1
	assert pair_1_10["max_overlap_hours"] == 216.0
	assert pair_1_10["max_active_overlap_hours"] == 216.0
	assert pair_1_10["project_ids"] == [101, 102]
	assert pair_1_10["mr_pairs"] == [
		{"mr_a_id": 5001, "mr_b_id": 5002},
		{"mr_a_id": 5010, "mr_b_id": 5015},
		{"mr_a_id": 5020, "mr_b_id": 5025},
	]
	assert pair_1_10["shared_files"] == [
		{"project_id": 101, "file_path": "src/auth.py"},
		{"project_id": 102, "file_path": "web/app.tsx"},
	]

	pair_20_30 = summary["actor_pairs"][1]
	assert pair_20_30["actor_a_id"] == 20
	assert pair_20_30["actor_b_id"] == 30
	assert pair_20_30["actor_a_name"] is None
	assert pair_20_30["actor_a_type"] == "unknown"
	assert pair_20_30["actor_a_role"] is None
	assert pair_20_30["actor_b_name"] is None
	assert pair_20_30["actor_b_type"] == "unknown"
	assert pair_20_30["actor_b_role"] is None
	assert pair_20_30["max_active_overlap_hours"] is None
	assert json.loads(json.dumps(summary)) == summary


def test_actor_conflicts_empty_and_full_dataset_active_pairs():
	empty_summary = summarize_actor_conflicts({"users": []}, {"conflicts": []})
	assert empty_summary == {
		"actor_pairs": [],
		"metrics": {
			"total_actor_pairs": 0,
			"active_actor_pairs": 0,
			"actors_in_conflicts": 0,
			"actors_in_active_conflicts": 0,
		},
	}

	dataset = read_analysis_dataset()
	conflicts = find_conflicts(dataset, "2026-05-01T00:00:00Z")
	summary = summarize_actor_conflicts(dataset, conflicts)
	assert summary["metrics"]["active_actor_pairs"] == 28


def test_indexed_matches_brute_force_on_small_synthetic_datasets():
	as_of = "2026-04-20T00:00:00Z"
	datasets = [
		{
			"merge_requests": [
				_mr(101, project_id=1, author_id=1, created_at="2026-04-01T00:00:00Z", changed_files=["b.py", "a.py"]),
				_mr(
					102,
					project_id=1,
					author_id=2,
					created_at="2026-04-02T00:00:00Z",
					merged_at="2026-04-10T00:00:00Z",
					changed_files=["a.py", "b.py"],
				),
				_mr(103, project_id=1, author_id=3, created_at="2026-04-05T00:00:00Z", changed_files=["a.py"]),
				_mr(104, project_id=1, author_id=1, created_at="2026-04-03T00:00:00Z", changed_files=["a.py"]),
				_mr(105, project_id=2, author_id=2, created_at="2026-04-01T00:00:00Z", changed_files=["a.py"]),
			]
		},
		{
			"merge_requests": [
				_mr(
					201,
					project_id=5,
					author_id=10,
					created_at="2026-04-01T00:00:00Z",
					merged_at="2026-04-05T00:00:00Z",
					changed_files=["x.py"],
				),
				_mr(
					202,
					project_id=5,
					author_id=20,
					created_at="2026-04-05T00:00:00Z",
					merged_at="2026-04-08T00:00:00Z",
					changed_files=["x.py"],
				),
				_mr(
					203,
					project_id=5,
					author_id=30,
					created_at="2026-04-02T00:00:00Z",
					merged_at="2026-04-06T12:00:00Z",
					changed_files=["x.py"],
				),
			]
		},
	]

	for ds in datasets:
		assert find_conflicts(ds, as_of) == _brute_force_conflicts(ds, as_of)

def test_many_non_overlapping_intervals_on_same_file():
    from datetime import datetime, timedelta, timezone
    from modules.conflicts import find_conflicts
    base = datetime(2020, 1, 1, tzinfo=timezone.utc)
    rows = [
        dict(id=i, project_id=1, author_id=i % 5, changed_files=["same.py"],
             created_at=(base + timedelta(days=i)).isoformat(),
             merged_at=(base + timedelta(days=i, hours=1)).isoformat(), state="merged")
        for i in range(1500)
    ]
    assert find_conflicts({"merge_requests": rows}, "2026-01-01T00:00:00Z")["metrics"]["total_conflicts"] == 0


def test_overlap_limit_fails_instead_of_truncating(monkeypatch):
    from modules import conflicts
    monkeypatch.setattr(conflicts, "MAX_CONFLICT_PAIRS", 1)
    rows = [dict(id=i, project_id=1, author_id=i, changed_files=["same.py"],
                 created_at="2026-01-01T00:00:00Z", state="opened")
            for i in range(3)]
    with pytest.raises(ValueError, match="overlapping MR pairs"):
        conflicts.find_conflicts({"merge_requests": rows}, "2026-02-01T00:00:00Z")
