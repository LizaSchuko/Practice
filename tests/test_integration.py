import csv
import io
import json
from copy import deepcopy

from modules.analysis_data import normalize_dataset, read_analysis_dataset
from modules.dependencies import find_dependencies
from modules.export import export_csv, export_json
from modules.recommendations import generate_recommendations
from modules.review_analysis import analyze_reviews

AS_OF = "2026-04-05T10:00:00Z"
SNAPSHOT = "2026-05-01T00:00:00Z"


def _run(dataset, threshold=48, as_of=AS_OF):
    from modules.pipeline import run_analysis

    return run_analysis(dataset, threshold_hours=threshold, as_of=as_of)


def _mr(mr_id, day, **changes):
    return {
        "id": mr_id, "iid": mr_id - 100, "project_id": 10, "author_id": mr_id - 100,
        "title": f"MR {mr_id}", "state": "opened", "description": "",
        "created_at": f"2026-04-{day:02d}T10:00:00Z", "target_branch": "main",
        "changed_files": [f"file-{mr_id}.py"], **changes,
    }


def _dataset(*mrs):
    return normalize_dataset({
        "merge_requests": list(mrs),
        "users": [{"id": user_id, "name": f"Actor {user_id}", "actor_type": actor_type}
                  for user_id, actor_type in ((1, "human"), (2, "ai_agent"), (3, "unknown"))],
        "projects": [{"id": 10, "path_with_namespace": "shop/web"},
                     {"id": 20, "path_with_namespace": "shop/api"}],
    })


def _edges(result):
    return [(row["source"], row["target"]) for row in result["dependencies"]["dependencies"]]


def _rules(result):
    return {row["rule_id"] for row in result["recommendations"]}


def _actor_edges(result):
    pairs = []
    for edge in result["graph"]["actor_edges"]:
        if "source_actor_id" in edge and "target_actor_id" in edge:
            pairs.append((edge["source_actor_id"], edge["target_actor_id"]))
        else:
            pairs.append((edge["source"], edge["target"]))
    return pairs


def test_participant_modules_exchange_results():
    dataset = _dataset(
        _mr(101, 2, description="Requires: !999"),
        _mr(102, 3, description="Depends on: !1"),
    )
    result = {
        "parameters": {"threshold_hours": 48, "as_of": AS_OF},
        "dependencies": find_dependencies(dataset, AS_OF),
        "review": analyze_reviews(dataset, 48, AS_OF),
    }
    result["recommendations"] = generate_recommendations(result)
    assert _edges(result) == [(101, 102)]
    assert _rules(result) == {"unresolved_dependency", "overdue_review"}
    assert json.loads(export_json(result)) == result
    with io.StringIO(export_csv(result, "overdue_reviews").decode("utf-8-sig")) as stream:
        rows = list(csv.DictReader(stream, delimiter=";"))
    assert [(row["mr_id"], float(row["waiting_hours"])) for row in rows] == [("101", 72)]


def test_pipeline_active_blocking_and_threshold():
    dataset = _dataset(_mr(101, 1), _mr(102, 2, description="Depends on: !1"))
    for threshold, overdue in ((24, True), (48, True), (72, False), (96, False)):
        result = _run(dataset, threshold)
        assert _edges(result) == [(101, 102)]
        blocking, = result["blocking"]["blockings"]
        assert (blocking["blocker_id"], blocking["blocked_id"]) == (101, 102)
        assert (blocking["blocker_actor_id"], blocking["blocked_actor_id"]) == (1, 2)
        assert blocking["duration_hours"] == 72
        assert blocking["is_active"] is True and blocking["threshold_exceeded"] is overdue
        assert _actor_edges(result) == [(1, 2)]
        assert (1 in {row["actor_id"] for row in result["graph"]["actor_bottlenecks"]}) == overdue
        assert ("overdue_blocking" in _rules(result)) == overdue
        assert result["conflicts"]["conflicts"] == []


def test_pipeline_finished_blocking():
    dataset = _dataset(
        _mr(101, 1, state="merged", merged_at="2026-04-04T10:00:00Z"),
        _mr(102, 2, description="Depends on: !1"),
    )
    result = _run(dataset)
    assert _edges(result) == [(101, 102)]
    blocking, = result["blocking"]["blockings"]
    assert blocking["duration_hours"] == 48
    assert blocking["is_active"] is False and blocking["threshold_exceeded"] is False
    assert result["graph"]["actor_bottlenecks"] == []
    assert "overdue_blocking" not in _rules(result)


def test_pipeline_cross_project_and_qualified_no_fallback():
    source = _mr(101, 1)
    target = _mr(102, 2, project_id=20, description="Depends on: !1\nRequires: shop/api!1")
    result = _run(_dataset(source, target))
    assert _edges(result) == [(101, 102)]
    blocking, = result["blocking"]["blockings"]
    assert (blocking["blocker_id"], blocking["blocked_id"], blocking["duration_hours"]) == (101, 102, 72)
    assert (blocking["blocker_actor_id"], blocking["blocked_actor_id"]) == (1, 2)
    assert _actor_edges(result) == [(1, 2)]
    unresolved, = result["dependencies"]["unresolved_references"]
    assert (unresolved["reference"], unresolved["reason"]) == ("shop/api!1", "not_found")


def test_pipeline_file_conflict_is_independent_of_dependencies():
    source = _mr(101, 1, changed_files=["same.py"])
    target = _mr(102, 2, changed_files=["same.py"])
    result = _run(_dataset(source, target))
    assert _edges(result) == []
    assert result["blocking"]["blockings"] == []
    conflict, = result["conflicts"]["conflicts"]
    assert set((conflict["mr_a_id"], conflict["mr_b_id"])) == {101, 102}
    assert "parallel_file_changes" in _rules(result)
    assert "overdue_blocking" not in _rules(result)
    closed = {**source, "state": "closed", "closed_at": "2026-04-01T18:00:00Z"}
    assert _run(_dataset(closed, target))["conflicts"]["conflicts"] == []


def test_pipeline_cycle_preserves_direction_and_actor_types():
    dataset = _dataset(
        _mr(101, 1, description="Depends on: !3"),
        _mr(102, 2, description="Depends on: !1"),
        _mr(103, 2, description="Depends on: !2"),
    )
    result = _run(dataset)
    assert set(_edges(result)) == {(101, 102), (102, 103), (103, 101)}
    cycles = result["graph"]["cycles"]
    assert cycles, "Expected the graph to contain a dependency cycle"
    for cycle in cycles:
        vertices = cycle[:-1] if cycle[0] == cycle[-1] else cycle
        assert set(zip(vertices, vertices[1:] + vertices[:1])) == set(_edges(result))
    assert set(_actor_edges(result)) == {(1, 2), (2, 3), (3, 1)}
    actor_types = {row["actor_id"]: row["actor_type"] for row in result["graph"]["actor_nodes"]}
    assert actor_types == {1: "human", 2: "ai_agent", 3: "unknown"}
    exported = list(csv.DictReader(io.StringIO(export_csv(result, "actors").decode("utf-8-sig")),
                                  delimiter=";"))
    assert {row["actor_type"] for row in exported} == set(actor_types.values())
    assert {"dependency_cycle", "unknown_actor_type"} <= _rules(result)


def test_pipeline_unresolved_reference_and_overdue_review():
    result = _run(_dataset(_mr(101, 2, description="Requires: !999")))
    assert result["dependencies"]["nodes"] == [101]
    assert _edges(result) == []
    assert result["dependencies"]["unresolved_references"][0]["reason"] == "not_found"
    assert result["blocking"]["blockings"] == []
    assert result["graph"]["actor_bottlenecks"] == []
    review, = result["review"]["overdue_reviews"]
    assert (review["mr_id"], review["waiting_hours"]) == (101, 72)
    assert {"unresolved_dependency", "overdue_review"} <= _rules(result)
    assert "overdue_blocking" not in _rules(result)


def test_pipeline_empty():
    result = _run(normalize_dataset({"merge_requests": []}))
    assert _edges(result) == result["blocking"]["blockings"] == []
    assert result["conflicts"]["conflicts"] == result["graph"]["cycles"] == []
    assert result["review"]["metrics"]["review_coverage_percent"] is None
    assert result["recommendations"] == []
    assert json.loads(export_json(result)) == result


def test_pipeline_full_snapshot():
    dataset = read_analysis_dataset()
    original = deepcopy(dataset)
    result = _run(dataset, as_of=SNAPSHOT)
    assert result == _run(dataset, as_of=SNAPSHOT)
    assert dataset == original
    assert result["parameters"]["threshold_hours"] == 48
    assert result["parameters"]["as_of"] == SNAPSHOT
    known_ids = {row["id"] for row in dataset["merge_requests"]}
    edges = _edges(result)
    assert len(edges) == len(set(edges)) and (5012, 5015) in edges
    assert all(source in known_ids and target in known_ids and source != target for source, target in edges)
    assert all(row["duration_hours"] is None or row["duration_hours"] >= 0
               for row in result["blocking"]["blockings"])
    details = result["review"]["merge_requests"]
    assert result["review"]["metrics"]["total_mrs"] == len(details)
    assert result["review"]["metrics"]["overdue_review_mrs"] == sum(
        row["threshold_exceeded"] is True for row in details
    )
    assert all(set(row["mr_ids"]) <= known_ids for row in result["recommendations"])
    assert json.loads(export_json(result)) == result
    assert export_csv(result, "dependencies")
