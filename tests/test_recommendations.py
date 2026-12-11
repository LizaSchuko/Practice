import json
from copy import deepcopy

from modules.recommendations import generate_recommendations


def test_all_rules_traceable_and_sorted():
    result = {
        "parameters": {"threshold_hours": 48},
        "graph": {
            "actor_bottlenecks": [{"actor_id": 1, "mr_ids": [101, 102], "blocked_actor_count": 1}],
            "actor_nodes": [{"actor_id": 9, "actor_type": "unknown"}],
            "cycles": [[103, 101, 102, 103]],
        },
        "blocking": {"blockings": [{
            "blocker_id": 101, "blocked_id": 102, "blocker_actor_id": 1, "blocked_actor_id": 2,
            "is_active": True, "threshold_exceeded": True, "duration_hours": 72,
        }]},
        "conflicts": {"conflicts": [{
            "mr_a_id": 101, "mr_b_id": 102, "actor_a_id": 1, "actor_b_id": 2,
            "is_active": True, "shared_files": ["src/app.py"],
        }]},
        "review": {
            "overdue_reviews": [{"mr_id": 102, "waiting_hours": 72}],
            "warnings": [{"mr_id": 103, "type": "invalid_review_date", "message": "Bad date"}],
        },
        "dependencies": {
            "unresolved_references": [{"target": 101, "reference": "!44", "reason": "not_found"}],
            "diagnostics": [{"mr_id": 102, "type": "blocked_without_reference"}],
        },
    }
    original = deepcopy(result)
    rows = generate_recommendations(result)
    assert [row["severity"] for row in rows] == ["high"] * 3 + ["medium"] * 2 + ["info"] * 4
    by_rule = {row["rule_id"]: row for row in rows}
    assert set(by_rule) == {
        "actor_bottleneck", "overdue_blocking", "dependency_cycle", "parallel_file_changes",
        "overdue_review", "unresolved_dependency", "blocked_without_reference",
        "unknown_actor_type", "review_data_warning",
    }
    assert by_rule["dependency_cycle"]["evidence"]["cycle"] == [103, 101, 102, 103]
    assert by_rule["overdue_blocking"]["evidence"]["threshold_hours"] == 48
    assert by_rule["overdue_review"]["mr_ids"] == [102]
    assert by_rule["unknown_actor_type"]["actor_ids"] == [9]
    assert by_rule["parallel_file_changes"]["evidence"]["shared_files"] == ["src/app.py"]
    assert by_rule["unresolved_dependency"]["evidence"]["reference"] == "!44"
    assert result == original and rows == json.loads(json.dumps(rows, allow_nan=False))
    assert generate_recommendations(result) == rows
    by_rule["parallel_file_changes"]["evidence"]["shared_files"].clear()
    assert result == original


def test_inactive_incomplete_and_duplicate_records():
    reference = {"target": 101, "reference": "!44", "reason": "not_found"}
    blocking = {"blocker_id": 101, "blocked_id": 102, "duration_hours": 72,
                "is_active": True, "threshold_exceeded": True}
    result = {
        "graph": {"cycles": [[1, 2, 3], [2, 3, 1], [1, 3, 2]]},
        "blocking": {"blockings": [
            {**blocking, "is_active": False}, {**blocking, "duration_hours": None},
            blocking, blocking, {**blocking, "blocker_id": 102, "blocked_id": 101},
        ]},
        "conflicts": {"conflicts": [{"mr_a_id": 101, "mr_b_id": 102, "is_active": False}]},
        "dependencies": {"unresolved_references": [
            reference, reference, {**reference, "reason": "ambiguous_reference"},
            {"reference": "!45", "reason": "not_found"},
        ]},
    }
    rows = generate_recommendations(result)
    assert len(rows) == 6
    assert {row["evidence"]["blocker_id"] for row in rows
            if row["rule_id"] == "overdue_blocking"} == {101, 102}
    unresolved = [row for row in rows if row["rule_id"] == "unresolved_dependency"]
    assert len({row["message"] for row in unresolved}) == 2
    assert all(row["mr_ids"] == [101] for row in unresolved)
    assert generate_recommendations({}) == []
    assert generate_recommendations({"review": None, "graph": {"actor_nodes": []}}) == []


def test_unknown_comment_date_preserves_each_warning_and_note_id():
    first = {"type": "unknown_comment_date", "target": 101, "note_id": 25, "evidence": "Requires: !12"}
    second = {**first, "note_id": 26}
    result = {"dependencies": {"warnings": [
        first, first, second, {"type": "unresolved_reference", "target": 101},
    ]}}
    rows = generate_recommendations(result)
    assert len(rows) == 2
    assert {row["evidence"]["note_id"] for row in rows} == {25, 26}
    for row in rows:
        assert row["rule_id"] == "unknown_comment_date"
        assert row["category"] == "data_quality" and row["severity"] == "info"
        assert row["mr_ids"] == [101]
        assert row["evidence"]["evidence"] == first["evidence"]
