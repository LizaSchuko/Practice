
import json
from copy import deepcopy

import pytest

from modules.analysis_data import normalize_dataset, read_analysis_dataset
from modules.graph_analysis import analyze_graph


def _inputs(authors, edges=(), active=(), inactive=(), users=None):
    """authors — словарь MR → автор. Блокировки задаются тройками (MR, MR, часы)."""
    if users is None:
        users = [
            {"id": actor_id, "actor_type": "human"}
            for actor_id in sorted(set(authors.values()) - {None})
        ]
    dataset = {
        "users": users,
        "merge_requests": [
            {"id": mr, "author_id": actor} for mr, actor in authors.items()
        ],
    }
    dependencies = {
        "nodes": list(authors),
        "dependencies": [{"source": s, "target": t} for s, t in edges],
    }
    blockings = []
    for is_active, records in [(True, active), (False, inactive)]:
        for source, target, duration in records:
            blockings.append({
                "blocker_id": source, "blocked_id": target,
                "duration_hours": duration, "is_active": is_active,
            })
    return dataset, dependencies, {"blockings": blockings}


def _analyze(authors, edges=(), active=(), inactive=(), users=None):
    inputs = _inputs(authors, edges, active, inactive, users)
    return analyze_graph(*inputs, threshold_hours=48.0)


def _assert_metrics(result):
    assert result["metrics"] == {
        "node_count": len(result["nodes"]),
        "edge_count": len(result["edges"]),
        "cycle_count": len(result["cycles"]),
        "bottleneck_count": len(result["bottlenecks"]),
        "actor_count": len(result["actor_nodes"]),
        "actor_edge_count": len(result["actor_edges"]),
        "actor_bottleneck_count": len(result["actor_bottlenecks"]),
        "blocked_actor_count": len({e["target"] for e in result["actor_edges"]}),
    }


def test_empty_graph():
    result = _analyze({})
    for key in ("nodes", "edges", "cycles", "cyclic_components", "bottlenecks",
                "actor_nodes", "actor_edges", "actor_bottlenecks"):
        assert result[key] == []
    _assert_metrics(result)


def test_one_dependency():
    result = _analyze({101: 1, 102: 2}, [(101, 102)], [(101, 102, 12)])
    assert result["edges"] == [{"source": 101, "target": 102, "is_blocking": True}]
    assert result["nodes"] == [
        {
            "id": 101, "is_blocked": False, "is_bottleneck": False,
            "in_degree": 0, "out_degree": 1, "directly_blocked_count": 1,
            "directly_dependent_count": 1, "transitively_dependent_count": 1,
            "indirectly_dependent_count": 0, "transitively_dependent_ids": [102],
        },
        {
            "id": 102, "is_blocked": True, "is_bottleneck": False,
            "in_degree": 1, "out_degree": 0, "directly_blocked_count": 0,
            "directly_dependent_count": 0, "transitively_dependent_count": 0,
            "indirectly_dependent_count": 0, "transitively_dependent_ids": [],
        },
    ]
    assert result["actor_edges"] == [{
        "source": 1, "target": 2, "active_blocking_count": 1,
        "max_blocking_hours": 12, "threshold_exceeded_count": 0,
        "mr_pairs": [{"blocker_id": 101, "blocked_id": 102, "duration_hours": 12}],
    }]
    assert [a["is_blocked"] for a in result["actor_nodes"]] == [False, True]
    assert result["cycles"] == result["bottlenecks"] == []
    _assert_metrics(result)


def test_graph_without_edges():
    r = _analyze({101: 1, 102: 2, 103: 3})
    assert [n["id"] for n in r["nodes"]] == [101, 102, 103]
    for node in r["nodes"]:
        assert node["in_degree"] == node["out_degree"] == 0
        assert node["is_blocked"] is node["is_bottleneck"] is False
        assert node["transitively_dependent_ids"] == []
    assert r["edges"] == r["actor_edges"] == r["cycles"] == r["bottlenecks"] == []
    _assert_metrics(r)


def test_isolated_node():
    r = _analyze({101: 1, 102: 2, 103: 3}, [(101, 102)], [(101, 102, 60)])
    node = r["nodes"][2]
    assert node["id"] == 103
    assert node["in_degree"] == node["out_degree"] == 0
    assert node["is_blocked"] is node["is_bottleneck"] is False
    assert node["transitively_dependent_ids"] == []
    assert r["metrics"]["node_count"] == 3
    assert r["metrics"]["edge_count"] == 1


def test_dependency_chain():
    edges = [(101, 102), (102, 103), (103, 104)]
    r = _analyze({101: 1, 102: 2, 103: 3, 104: 4}, edges,
                 [(s, t, 24) for s, t in edges])
    assert [(e["source"], e["target"]) for e in r["edges"]] == edges
    assert all(e["is_blocking"] for e in r["edges"])
    assert [n["is_blocked"] for n in r["nodes"]] == [False, True, True, True]
    first = r["nodes"][0]
    assert first["directly_blocked_count"] == first["directly_dependent_count"] == 1
    assert first["transitively_dependent_ids"] == [102, 103, 104]
    assert first["transitively_dependent_count"] == 3
    assert first["indirectly_dependent_count"] == 2
    assert r["cycles"] == r["cyclic_components"] == r["bottlenecks"] == []
    assert all(not n["is_bottleneck"] for n in r["nodes"])
    _assert_metrics(r)


def test_in_and_out_degrees():
    edges = [(101, 102), (101, 103), (102, 104), (103, 104), (102, 103)]
    r = _analyze({104: 4, 103: 3, 102: 2, 101: 1}, edges, [(101, 102, 10)])
    assert {n["id"]: (n["in_degree"], n["out_degree"]) for n in r["nodes"]} == {
        101: (0, 2), 102: (1, 2), 103: (2, 1), 104: (2, 0)
    }
    assert r["metrics"]["edge_count"] == 5


def test_multiple_paths_do_not_duplicate_targets():
    edges = [(1, 2), (1, 3), (2, 4), (3, 4), (2, 3)]
    r = _analyze({1: 1, 2: 2, 3: 3, 4: 4}, edges)
    first = r["nodes"][0]
    assert first["transitively_dependent_ids"] == [2, 3, 4]
    assert first["transitively_dependent_count"] == 3
    assert first["directly_dependent_count"] == 2
    assert first["indirectly_dependent_count"] == 1
    assert first["directly_blocked_count"] == 0
    assert r["actor_edges"] == []


@pytest.mark.parametrize("edges, cycles, components", [
    pytest.param([(3, 2), (2, 1), (1, 3)], [[1, 3, 2]], [[1, 2, 3]], id="directed"),
    pytest.param([(1, 2), (2, 1), (3, 4), (4, 3)],
                 [[1, 2], [3, 4]], [[1, 2], [3, 4]], id="independent"),
    pytest.param([(1, 2), (2, 1), (2, 3), (3, 2), (3, 4)],
                 [[1, 2], [2, 3]], [[1, 2, 3]], id="shared-vertex"),
])
def test_cyclic_dependency(edges, cycles, components):
    r = _analyze({4: 4, 3: 3, 2: 2, 1: 1}, edges,
                 inactive=[(s, t, 72) for s, t in edges])
    assert r["cycles"] == cycles
    assert r["cyclic_components"] == components
    assert all(n["id"] not in n["transitively_dependent_ids"] for n in r["nodes"])
    assert all(not e["is_blocking"] for e in r["edges"])
    assert r["bottlenecks"] == r["actor_edges"] == []
    _assert_metrics(r)


def test_active_self_loop():
    r = _analyze({101: 1, 102: 2}, [(101, 101), (101, 102)],
                 [(101, 101, 72), (101, 102, 12)])
    first = r["nodes"][0]
    assert first["is_blocked"] is True
    assert first["is_bottleneck"] is False
    assert (first["in_degree"], first["out_degree"]) == (1, 2)
    assert first["directly_blocked_count"] == first["directly_dependent_count"] == 1
    assert first["transitively_dependent_ids"] == [102]
    assert r["cycles"] == r["cyclic_components"] == [[101]]
    assert r["bottlenecks"] == r["actor_bottlenecks"] == []
    assert len(r["actor_edges"]) == 1
    assert len(r["edges"]) == 2 and all(e["is_blocking"] for e in r["edges"])


@pytest.mark.parametrize("duration, active, expected", [
    pytest.param(24, True, False, id="below"),
    pytest.param(48, True, False, id="equal"),
    pytest.param(48.00001, True, True, id="above-no-rounding"),
    pytest.param(72, False, False, id="completed"),
    pytest.param(None, True, False, id="unknown"),
])
def test_threshold(duration, active, expected):
    pair = [(101, 102, duration)]
    r = _analyze({101: 1, 102: 2}, [(101, 102)],
                 active=pair if active else [], inactive=[] if active else pair)
    assert r["nodes"][0]["is_bottleneck"] is expected
    assert r["actor_nodes"][0]["is_bottleneck"] is expected
    assert bool(r["bottlenecks"]) is bool(r["actor_bottlenecks"]) is expected
    assert r["edges"][0]["is_blocking"] is active
    assert r["actor_nodes"][1]["is_blocked"] is active
    assert r["actor_nodes"][0]["max_blocking_hours"] == (duration if active else None)
    if active:
        edge, = r["actor_edges"]
        assert edge["max_blocking_hours"] == duration
        assert edge["mr_pairs"][0]["duration_hours"] == duration
        assert edge["threshold_exceeded_count"] == int(expected)
    else:
        assert r["actor_edges"] == []
    _assert_metrics(r)


@pytest.mark.parametrize("threshold", [
    -1, -0.01, True, False, "48", None, float("nan"), float("inf"), -float("inf"),
])
def test_invalid_threshold(threshold):
    with pytest.raises(ValueError):
        analyze_graph(*_inputs({}), threshold_hours=threshold)


@pytest.fixture
def two_dependencies():
    return _inputs({101: 1, 102: 2, 103: 3}, [(101, 102), (101, 103)],
                   [(101, 102, 72), (101, 103, 12)])


def test_change_threshold_keeps_active_edges(two_dependencies):
    low = analyze_graph(*two_dependencies, threshold_hours=0)
    high = analyze_graph(*two_dependencies, threshold_hours=72)
    assert low["edges"] == high["edges"]
    assert low["bottlenecks"] == [{"mr_id": 101, "directly_blocked_count": 2}]
    assert low["actor_bottlenecks"][0]["threshold_exceeded_count"] == 2
    assert high["actor_bottlenecks"] == high["bottlenecks"] == []
    assert high["nodes"][0]["directly_blocked_count"] == 2
    for result in (low, high):
        assert [(e["source"], e["target"]) for e in result["actor_edges"]] == [
            (1, 2), (1, 3)
        ]
        _assert_metrics(result)


@pytest.mark.parametrize("active, inactive, flags, expected", [
    pytest.param([(101, 102, 72), (101, 103, 12)], [], [True, True], True, id="two-active"),
    pytest.param([(101, 102, 24), (101, 103, 12)], [], [True, True], False, id="two-short"),
    pytest.param([(101, 103, 12)], [(101, 102, 72)], [False, True], False, id="one-completed"),
    pytest.param([], [(101, 102, 72), (101, 103, 12)], [False, False], False, id="both-completed"),
])
def test_bottleneck_by_activity(active, inactive, flags, expected):
    r = _analyze({101: 1, 102: 2, 103: 3}, [(101, 102), (101, 103)], active, inactive)
    assert r["nodes"][0]["out_degree"] == 2
    assert r["nodes"][0]["directly_blocked_count"] == sum(flags)
    assert [n["is_blocked"] for n in r["nodes"]] == [False, *flags]
    assert [e["is_blocking"] for e in r["edges"]] == flags
    assert [n["is_bottleneck"] for n in r["nodes"]] == [expected, False, False]
    assert r["metrics"]["bottleneck_count"] == int(expected)
    assert r["metrics"]["actor_bottleneck_count"] == int(expected)
    _assert_metrics(r)


# Граф акторов.
@pytest.fixture
def team():
    users = [
        {"id": 1, "name": "Иван", "actor_type": "human", "role": "Developer"},
        {"id": 2, "name": "Backend", "actor_type": "ai_agent"},
        {"id": 3, "actor_type": "unknown"},
        {"id": 4, "name": "Анна"},
    ]
    return _inputs(
        {101: 1, 102: 2, 103: 1, 104: 2, 105: 1, 106: 3},
        [(101, 102), (103, 104), (105, 106)],
        [(103, 104, 12), (105, 106, None), (101, 102, 72)],
        users=users,
    )


def test_actor_aggregation_and_traceability(team):
    r = analyze_graph(*team, threshold_hours=48)
    assert r["actor_nodes"][0] == {
        "actor_id": 1, "name": "Иван", "actor_type": "human", "role": "Developer",
        "is_blocked": False, "is_bottleneck": True, "in_degree": 0, "out_degree": 2,
        "blocked_actor_count": 2, "active_blocking_count": 3, "max_blocking_hours": 72,
    }
    assert r["actor_edges"][0] == {
        "source": 1, "target": 2, "active_blocking_count": 2,
        "max_blocking_hours": 72, "threshold_exceeded_count": 1,
        "mr_pairs": [
            {"blocker_id": 101, "blocked_id": 102, "duration_hours": 72},
            {"blocker_id": 103, "blocked_id": 104, "duration_hours": 12},
        ],
    }
    assert r["actor_bottlenecks"] == [{
        "actor_id": 1, "blocked_actor_ids": [2, 3], "blocked_actor_count": 2,
        "active_blocking_count": 3, "threshold_exceeded_count": 1,
        "max_blocking_hours": 72, "threshold_hours": 48,
        "mr_ids": [101, 102, 103, 104, 105, 106],
    }]
    assert r["metrics"]["actor_edge_count"] == 2
    assert r["actor_nodes"][1]["actor_type"] == "ai_agent"
    assert r["actor_nodes"][1]["in_degree"] == 1
    assert r["actor_nodes"][2]["actor_type"] == "unknown"
    assert r["actor_nodes"][2]["is_blocked"] is True
    _assert_metrics(r)


def test_isolated_actor_without_mr(team):
    r = analyze_graph(*team, threshold_hours=48)
    assert r["actor_nodes"][-1] == {
        "actor_id": 4, "name": "Анна", "actor_type": "unknown", "role": None,
        "is_blocked": False, "is_bottleneck": False, "in_degree": 0, "out_degree": 0,
        "blocked_actor_count": 0, "active_blocking_count": 0, "max_blocking_hours": None,
    }


def test_mutual_blockings():
    r = _analyze({1: 10, 2: 20}, [(1, 2), (2, 1)], [(1, 2, 72), (2, 1, 2)])
    assert [(e["source"], e["target"]) for e in r["actor_edges"]] == [(10, 20), (20, 10)]
    assert [n["is_blocked"] for n in r["actor_nodes"]] == [True, True]
    assert [n["is_bottleneck"] for n in r["actor_nodes"]] == [True, False]


def test_two_actors_block_one_person():
    r = _analyze({1: 10, 2: 20, 3: 30}, [(1, 3), (2, 3)], [(1, 3, 5), (2, 3, 8)])
    assert r["metrics"]["blocked_actor_count"] == 1
    assert r["actor_nodes"][2]["in_degree"] == 2
    _assert_metrics(r)


def test_same_author_keeps_mr_edge_only():
    r = _analyze({1: 10, 2: 10}, [(1, 2)], [(1, 2, 72)])
    assert r["edges"] == [{"source": 1, "target": 2, "is_blocking": True}]
    assert r["actor_edges"] == r["actor_bottlenecks"] == []
    assert r["actor_nodes"][0]["active_blocking_count"] == 0


@pytest.mark.parametrize("missing", [1, 2], ids=["blocker", "blocked"])
@pytest.mark.parametrize("remove_field", [True, False], ids=["absent", "null"])
def test_unknown_author_id(missing, remove_field):
    """Без ID автора блокировка сохраняется только на уровне MR."""
    data, dep, blk = _inputs({1: 10, 2: 20}, [(1, 2)], [(1, 2, 72)])
    mr = data["merge_requests"][missing - 1]
    if remove_field:
        mr.pop("author_id")
    else:
        mr["author_id"] = None

    result = analyze_graph(data, dep, blk, 48)
    assert [a["actor_id"] for a in result["actor_nodes"]] == [10, 20]
    assert result["actor_edges"] == []
    assert result["actor_bottlenecks"] == []
    assert result["edges"][0]["is_blocking"] is True


def test_known_author_missing_from_users():
    r = _analyze({1: 10, 2: 20}, [(1, 2)], [(1, 2, 72)], users=[{"id": 20}])
    source = r["actor_nodes"][0]
    assert source["actor_id"] == 10
    assert source["actor_type"] == "unknown"
    assert source["name"] is source["role"] is None
    assert r["actor_bottlenecks"][0]["actor_id"] == 10


def test_duplicate_dependencies_and_blockings():
    args = ({101: 1, 102: 2}, [(101, 102)], [(101, 102, 24)])
    expected = _analyze(*args)
    r = _analyze(args[0], args[1] * 2, args[2] * 2)
    assert r == expected
    assert r["nodes"][0]["directly_blocked_count"] == 1
    assert r["actor_edges"][0]["active_blocking_count"] == 1
    assert r["actor_nodes"][0]["active_blocking_count"] == 1
    assert r["actor_bottlenecks"] == r["bottlenecks"] == []


def test_result_is_independent_of_input_order(team):
    data, dep, blk = team
    dep["dependencies"].extend([{"source": 102, "target": 101},
                                {"source": 104, "target": 103}])
    original = analyze_graph(data, dep, blk, 48)
    assert original["cycles"] == [[101, 102], [103, 104]]
    for records in (data["users"], data["merge_requests"], dep["nodes"],
                    dep["dependencies"], blk["blockings"]):
        records.reverse()
    assert analyze_graph(data, dep, blk, 48) == original


def test_input_dictionaries_are_unchanged(team):
    before = deepcopy(team)
    analyze_graph(*team, threshold_hours=48)
    assert team == before


def test_result_is_json_compatible(team):
    result = analyze_graph(*team, threshold_hours=48)
    assert json.loads(json.dumps(result, allow_nan=False)) == result


def test_normalized_dataset_actor_graph():
    raw_dataset = {
        "users": [
            {"id": 1, "name": "Иван", "actor_type": "human"},
            {"id": 2, "name": "AI Backend", "actor_type": "ai_agent"},
        ],
        "merge_requests": [
            {
                "id": 101, "iid": 11, "project_id": 1, "author_id": 1,
                "created_at": "2026-04-10T12:00:00Z",
            },
            {
                "id": 102, "iid": 12, "project_id": 1, "author_id": 2,
                "created_at": "2026-04-11T12:00:00Z",
            },
        ],
    }
    dataset = normalize_dataset(raw_dataset)
    assert all("author" not in mr for mr in dataset["merge_requests"])
    assert {mr["id"]: mr["author_id"] for mr in dataset["merge_requests"]} == {
        101: 1, 102: 2,
    }
    dependencies = {
        "nodes": [101, 102],
        "dependencies": [{"source": 101, "target": 102}],
    }
    blockings = {"blockings": [{
        "blocker_id": 101, "blocked_id": 102,
        "duration_hours": 72.0, "is_active": True,
    }]}

    result = analyze_graph(dataset, dependencies, blockings, 48.0)

    _assert_metrics(result)
    assert result["metrics"]["actor_count"] == 2
    assert result["metrics"]["actor_edge_count"] == 1
    assert result["metrics"]["actor_bottleneck_count"] == 1
    edge, = result["actor_edges"]
    assert (edge["source"], edge["target"]) == (1, 2)
    assert edge["max_blocking_hours"] == 72.0
    bottleneck, = result["actor_bottlenecks"]
    assert bottleneck["actor_id"] == 1
    assert bottleneck["mr_ids"] == [101, 102]


def test_full_dataset_graph_structure():
    dataset = read_analysis_dataset()
    mr_ids = sorted(mr["id"] for mr in dataset["merge_requests"])
    actor_ids = sorted(user["id"] for user in dataset["users"])
    # Рёбра намеренно не передаются. Реальные 47 рёбер проверяются отдельно.
    dependencies = {"nodes": mr_ids, "dependencies": []}
    result = analyze_graph(dataset, dependencies, {"blockings": []}, 48.0)

    _assert_metrics(result)
    assert result["metrics"]["node_count"] == 240
    assert result["metrics"]["actor_count"] == 16
    assert [node["id"] for node in result["nodes"]] == mr_ids
    assert [node["actor_id"] for node in result["actor_nodes"]] == actor_ids
    for key in ("edges", "actor_edges", "cycles", "cyclic_components",
                "bottlenecks", "actor_bottlenecks"):
        assert result[key] == []


@pytest.mark.skip(reason="Модули dependencies и blocking пока содержат заглушки")
def test_full_dataset_integration():
    from modules.dependencies import find_dependencies
    from modules.blocking import find_blocking

    dataset = read_analysis_dataset()
    as_of = "2026-05-01T00:00:00Z"
    threshold = 48.0
    dependencies = find_dependencies(dataset, as_of)
    blockings = find_blocking(dataset, dependencies, threshold, as_of)
    result = analyze_graph(dataset, dependencies, blockings, threshold)

    _assert_metrics(result)
    assert result["metrics"]["node_count"] == 240
    assert result["metrics"]["edge_count"] == 47
    assert result["metrics"]["cycle_count"] == 0
    assert result["metrics"]["actor_count"] == 16


def test_cycle_limit_fails_instead_of_truncating(monkeypatch):
    import networkx as nx
    from modules import graph_analysis
    monkeypatch.setattr(graph_analysis, "MAX_DEPENDENCY_CYCLES", 1)
    graph = nx.DiGraph([(1, 2), (2, 1), (2, 3), (3, 2)])
    with pytest.raises(ValueError, match="dependency cycles"):
        graph_analysis._find_cycles(graph)
