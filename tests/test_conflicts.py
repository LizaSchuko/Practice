from __future__ import annotations

import copy
import json

import pytest

from modules.analysis_data import read_analysis_dataset
from modules.conflicts import find_conflicts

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
			# Касание границ: MR 1 закрыт в 04-05, MR 2 открыт с 04-05 -> пересечения нет
			_mr(1, author_id=100, created_at="2026-04-01T00:00:00Z", merged_at="2026-04-05T00:00:00Z"),
			_mr(2, author_id=200, created_at="2026-04-05T00:00:00Z"),
			# Мерж/закрытие после as_of (2026-05-01T00:00:00Z): на момент as_of оба открыты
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
			# Завершение строго в момент as_of -> неактивен на момент as_of
			_mr(
				5,
				author_id=500,
				created_at="2026-04-20T00:00:00Z",
				merged_at="2026-05-01T00:00:00Z",
			),
			# Дробное пересечение: 90 минут = 1.5 часа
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
			# Некорректная последовательность дат (merged_at < created_at): пустой интервал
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


def test_normalized_fields_unknown_actor_and_ignored_raw_diffs():
	dataset = {
		"diffs": [
			{"mr_iid": 1, "file_path": "src/a.py"},
			{"mr_iid": 2, "file_path": "src/a.py"},
		],
		"merge_requests": [
			# Известный автор с actor_type="unknown" должен учитываться
			_mr(1, project_id=10, author_id=111, actor_type="unknown", changed_files=["src/shared.py"]),
			_mr(2, project_id=10, author_id=222, actor_type="human", changed_files=["src/shared.py"]),
			# Одинаковый iid=1 в другом проекте (project_id=20) с сырыми diffs не должен пересекаться с MR 1
			_mr(
				3,
				project_id=20,
				author_id=333,
				changed_files=[],
				files_known=True,
				extra={"iid": 1, "files": ["src/a.py"], "author": {"id": 999}},
			),
			# files_known=False исключается
			_mr(4, project_id=10, author_id=444, changed_files=["src/shared.py"], files_known=False),
			# Пустой changed_files исключается
			_mr(5, project_id=10, author_id=555, changed_files=[], files_known=True),
			# author_id=None исключается даже при наличии вложенного author.id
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