import json
from copy import deepcopy
from datetime import datetime
from unittest import TestCase

from modules.analysis_data import read_analysis_dataset
from modules.review_analysis import analyze_reviews

AS_OF = "2026-04-05T10:00:00Z"


def _mr(mr_id, day=2, **fields):
    return {"id": mr_id, "project_id": 1, "author_id": 1, "actor_type": "human",
            "created_at": f"2026-04-{day:02d}T10:00:00Z", **fields}


def test_review_durations_threshold_and_status_metrics():
    dataset = {"merge_requests": [
        _mr(1, first_review_at="2026-04-02T10:00:00Z"),
        _mr(2, first_review_at="2026-04-04T10:00:00Z"),
        _mr(3), _mr(4, day=3), _mr(5, day=4),
        _mr(6, closed_at="2026-04-03T10:00:00Z"),
        _mr(7, first_review_at="2026-04-01T10:00:00Z"),
    ]}
    result = analyze_reviews(dataset, 48, AS_OF)
    rows = result["merge_requests"]
    assert [row["time_to_review_hours"] for row in rows] == [0, 48, None, None, None, None, None]
    assert [row["threshold_exceeded"] for row in rows] == [
        False, False, True, False, False, False, None,
    ]
    assert rows[-2]["review_status"] == "finished_without_review"
    assert rows[-1]["review_status"] == "unknown"
    metrics = result["metrics"]
    assert metrics["average_review_hours"] == metrics["median_review_hours"] == 24
    assert (metrics["min_review_hours"], metrics["max_review_hours"]) == (0, 48)
    assert (metrics["average_waiting_hours"], metrics["max_waiting_hours"]) == (48, 72)
    assert metrics["review_coverage_percent"] == 100 * 2 / 7
    assert sum(metrics[key] for key in ("reviewed_mrs", "waiting_mrs",
                                       "finished_without_review_mrs", "unknown_review_mrs")) == 7


def test_historical_dates_and_invalid_chronology():
    dataset = {"merge_requests": [
        _mr(1, day=6),
        _mr(2, merged_at="2026-04-06T10:00:00Z", first_review_at="2026-04-06T09:00:00Z"),
        _mr(3, closed_at="2026-04-06T10:00:00Z"),
        _mr(4, merged_at="2026-04-01T00:00:00Z"),
        _mr(5, closed_at="2026-04-03T10:00:00Z", first_review_at="2026-04-04T10:00:00Z"),
        _mr(6, created_at=None),
        _mr(7, state="merged"),
    ]}
    result = analyze_reviews(dataset, 48, AS_OF)
    assert [row["mr_id"] for row in result["merge_requests"]] == [2, 3, 4, 5, 6, 7]
    assert [row["state_as_of"] for row in result["merge_requests"]] == [
        "opened", "opened", "unknown", "closed", "unknown", "unknown",
    ]
    assert result["merge_requests"][0]["first_review_at"] is None
    assert [row["mr_id"] for row in result["warnings"]] == [4, 5, 6, 7]


def test_grouping_order_empty_groups_and_serialization():
    dataset = {
        "projects": [{"id": 2, "path_with_namespace": "shop/api"}],
        "users": [{"id": 1, "actor_type": "human"}, {"id": 2, "actor_type": "ai_agent"}],
        "merge_requests": [_mr(4, author_id=None), _mr(3), _mr(2, day=1, author_id=2,
                                                                actor_type="ai_agent")],
    }
    original = deepcopy(dataset)
    result = analyze_reviews(dataset, 48, AS_OF)
    assert [row["mr_id"] for row in result["overdue_reviews"]] == [2, 3, 4]
    assert [group["actor_id"] for group in result["by_actor"]] == [1, 2, None]
    assert result["by_project"][1]["metrics"]["total_mrs"] == 0
    assert [group["actor_type"] for group in result["by_actor_type"]] == [
        "human", "ai_agent", "unknown",
    ]
    assert [group["mr_ids"] for group in result["by_actor_type"]] == [[3], [2], [4]]
    assert result == analyze_reviews(dataset, 48, AS_OF) == json.loads(json.dumps(result))
    assert dataset == original


def test_empty_and_invalid_parameters():
    result = analyze_reviews({}, 0, AS_OF)
    assert result["metrics"]["review_coverage_percent"] is None
    assert result["metrics"]["average_review_hours"] is None
    assert result["overdue_reviews"] == []
    for threshold in (-1, float("nan"), float("inf"), True, "48"):
        with TestCase().assertRaises(ValueError):
            analyze_reviews({}, threshold, AS_OF)
    for date in (None, "not a date", "2026-04-01T00:00:00"):
        with TestCase().assertRaises(ValueError):
            analyze_reviews({}, 48, date)


def test_review_analysis_on_full_dataset():
    dataset = read_analysis_dataset()
    original = deepcopy(dataset)
    snapshot = "2026-05-01T00:00:00Z"
    cutoff = datetime.fromisoformat(snapshot)
    result = analyze_reviews(dataset, 48, snapshot)
    rows = result["merge_requests"]
    mrs = {mr["id"]: mr for mr in dataset["merge_requests"]}

    assert len(rows) == result["metrics"]["total_mrs"] == 240
    assert {row["mr_id"] for row in rows} == set(mrs)
    assert result["metrics"]["reviewed_mrs"] == 150
    assert result["metrics"]["review_coverage_percent"] == 62.5
    assert len(result["overdue_reviews"]) == result["metrics"]["overdue_review_mrs"] == 37
    for row in result["overdue_reviews"]:
        created_at = datetime.fromisoformat(mrs[row["mr_id"]]["created_at"])
        assert row["waiting_hours"] == (cutoff - created_at).total_seconds() / 3600 > 48
        assert row["review_status"] == "waiting"
    assert dataset == original


def test_review_after_completion_does_not_affect_earlier_snapshots():
    dataset = {"merge_requests": [_mr(
        1, state="closed", closed_at="2026-04-04T10:00:00Z",
        first_review_at="2026-04-06T10:00:00Z",
    )]}
    earlier = analyze_reviews(dataset, 12, "2026-04-03T10:00:00Z")
    row, = earlier["merge_requests"]
    assert row["review_status"] == "waiting"
    assert row["waiting_hours"] == 24 and row["threshold_exceeded"] is True
    assert row["first_review_at"] is None and earlier["warnings"] == []

    before_review = analyze_reviews(dataset, 12, AS_OF)
    row, = before_review["merge_requests"]
    assert row["review_status"] == "finished_without_review"
    assert row["first_review_at"] is None and before_review["warnings"] == []

    at_review = analyze_reviews(dataset, 12, "2026-04-06T10:00:00Z")
    row, = at_review["merge_requests"]
    assert row["review_status"] == "unknown"
    assert at_review["warnings"][0]["type"] == "invalid_review_date"
