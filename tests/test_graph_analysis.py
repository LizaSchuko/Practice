import json
from copy import deepcopy

import pytest

from modules.graph_analysis import analyze_graph


def _dependencies(nodes, edges):
    return {
        "nodes": nodes,
        "dependencies": [
            {"source": source, "target": target}
            for source, target in edges
        ],
    }


def _blockings(active=(), inactive=()):
    return {
        "blockings": [
            {"blocker_id": source, "blocked_id": target, "is_active": True}
            for source, target in active
        ] + [
            {"blocker_id": source, "blocked_id": target, "is_active": False}
            for source, target in inactive
        ]
    }


def test_one_dependency():
    dependencies = _dependencies([101, 102], [(101, 102)])
    blockings = _blockings(active=[(101, 102)])

    result = analyze_graph(dependencies, blockings)

    assert result == {
        "nodes": [
            {
                "id": 101, "is_blocked": False, "is_bottleneck": False,
                "in_degree": 0, "out_degree": 1,
            },
            {
                "id": 102, "is_blocked": True, "is_bottleneck": False,
                "in_degree": 1, "out_degree": 0,
            },
        ],
        "edges": [
            {"source": 101, "target": 102, "is_blocking": True}
        ],
        "cycles": [],
        "bottlenecks": [],
        "metrics": {
            "node_count": 2, "edge_count": 1,
            "cycle_count": 0, "bottleneck_count": 0,
        },
    }


def test_graph_without_edges():
    result = analyze_graph(_dependencies([101, 102, 103], []), _blockings())

    assert [node["id"] for node in result["nodes"]] == [101, 102, 103]
    for node in result["nodes"]:
        assert node["in_degree"] == 0
        assert node["out_degree"] == 0
        assert node["is_blocked"] is False
        assert node["is_bottleneck"] is False
    assert result["edges"] == []
    assert result["cycles"] == []
    assert result["bottlenecks"] == []
    assert result["metrics"] == {
        "node_count": 3, "edge_count": 0,
        "cycle_count": 0, "bottleneck_count": 0,
    }


def test_isolated_node():
    result = analyze_graph(
        _dependencies([101, 102, 103], [(101, 102)]),
        _blockings(active=[(101, 102)]),
    )

    assert result["metrics"]["node_count"] == 3
    assert result["metrics"]["edge_count"] == 1
    assert result["nodes"][2] == {
        "id": 103, "is_blocked": False, "is_bottleneck": False,
        "in_degree": 0, "out_degree": 0,
    }


def test_dependency_chain():
    edges = [(101, 102), (102, 103), (103, 104)]
    result = analyze_graph(
        _dependencies([101, 102, 103, 104], edges),
        _blockings(active=edges),
    )

    assert result["edges"] == [
        {"source": 101, "target": 102, "is_blocking": True},
        {"source": 102, "target": 103, "is_blocking": True},
        {"source": 103, "target": 104, "is_blocking": True},
    ]
    assert [node["is_blocked"] for node in result["nodes"]] == [
        False, True, True, True
    ]
    assert result["cycles"] == []
    assert result["bottlenecks"] == []
    assert all(not node["is_bottleneck"] for node in result["nodes"])
    assert result["metrics"] == {
        "node_count": 4, "edge_count": 3,
        "cycle_count": 0, "bottleneck_count": 0,
    }


def test_cyclic_dependency():
    edges = [(103, 102), (102, 101), (101, 103)]
    result = analyze_graph(
        _dependencies([103, 102, 101], edges),
        _blockings(inactive=edges),
    )

    assert result["cycles"] == [[101, 103, 102]]
    assert result["metrics"]["cycle_count"] == 1
    assert result["metrics"]["edge_count"] == 3
    assert result["bottlenecks"] == []
    assert all(edge["is_blocking"] is False for edge in result["edges"])


@pytest.fixture
def two_dependencies():
    return _dependencies([101, 102, 103], [(101, 102), (101, 103)])


@pytest.mark.parametrize(
    "active, inactive, expected_blocked, expected_bottlenecks",
    [
        pytest.param(
            [(101, 102), (101, 103)], [],
            [False, True, True],
            [{"mr_id": 101, "directly_blocked_count": 2}],
            id="two-active",
        ),
        pytest.param(
            [(101, 102)], [(101, 103)],
            [False, True, False], [],
            id="one-completed",
        ),
        pytest.param(
            [], [(101, 102), (101, 103)],
            [False, False, False], [],
            id="both-completed",
        ),
    ],
)
def test_bottleneck_by_activity(
    two_dependencies, active, inactive, expected_blocked, expected_bottlenecks
):
    result = analyze_graph(two_dependencies, _blockings(active, inactive))

    assert result["nodes"][0]["out_degree"] == 2
    assert result["metrics"]["edge_count"] == 2
    assert result["bottlenecks"] == expected_bottlenecks
    assert result["metrics"]["bottleneck_count"] == len(expected_bottlenecks)
    assert [node["is_bottleneck"] for node in result["nodes"]] == [
        bool(expected_bottlenecks), False, False
    ]
    assert [node["is_blocked"] for node in result["nodes"]] == expected_blocked
    assert result["edges"] == [
        {"source": 101, "target": 102, "is_blocking": expected_blocked[1]},
        {"source": 101, "target": 103, "is_blocking": expected_blocked[2]},
    ]


def test_empty_graph():
    result = analyze_graph(_dependencies([], []), _blockings())

    assert result == {
        "nodes": [],
        "edges": [],
        "cycles": [],
        "bottlenecks": [],
        "metrics": {
            "node_count": 0, "edge_count": 0,
            "cycle_count": 0, "bottleneck_count": 0,
        },
    }


def test_in_and_out_degrees():
    result = analyze_graph(
        _dependencies(
            [104, 103, 102, 101],
            [(101, 102), (101, 103), (102, 104), (103, 104), (102, 103)],
        ),
        _blockings(active=[(101, 102)]),
    )

    degrees = {
        node["id"]: (node["in_degree"], node["out_degree"])
        for node in result["nodes"]
    }
    assert degrees == {
        101: (0, 2),
        102: (1, 2),
        103: (2, 1),
        104: (2, 0),
    }
    assert result["metrics"]["edge_count"] == 5


def test_duplicate_dependencies_and_blockings():
    pairs = [(101, 102), (101, 102)]
    result = analyze_graph(_dependencies([101, 102], pairs), _blockings(active=pairs))

    assert result["edges"] == [
        {"source": 101, "target": 102, "is_blocking": True}
    ]
    assert result["metrics"]["edge_count"] == 1
    assert result["nodes"][0]["out_degree"] == 1
    assert result["nodes"][1]["in_degree"] == 1
    assert result["bottlenecks"] == []
    assert result["metrics"]["bottleneck_count"] == 0


def test_active_self_loop():
    pairs = [(101, 101), (101, 102)]
    result = analyze_graph(_dependencies([101, 102], pairs), _blockings(active=pairs))

    assert result["edges"] == [
        {"source": 101, "target": 101, "is_blocking": True},
        {"source": 101, "target": 102, "is_blocking": True},
    ]
    assert result["nodes"][0] == {
        "id": 101, "is_blocked": True, "is_bottleneck": False,
        "in_degree": 1, "out_degree": 2,
    }
    assert result["cycles"] == [[101]]
    assert result["bottlenecks"] == []


def test_result_is_independent_of_input_order():
    nodes = [101, 102, 103, 104]
    pairs = [(101, 102), (101, 103), (102, 101), (102, 104), (104, 102)]
    original = analyze_graph(_dependencies(nodes, pairs), _blockings(active=pairs))
    reordered = analyze_graph(
        _dependencies(nodes[::-1], pairs[::-1]),
        _blockings(active=pairs[::-1]),
    )

    assert original["cycles"] == [[101, 102], [102, 104]]
    assert [item["mr_id"] for item in original["bottlenecks"]] == [101, 102]
    assert reordered == original


def test_input_dictionaries_are_unchanged():
    dependencies = _dependencies([103, 101, 102], [(101, 103), (101, 102)])
    blockings = _blockings(active=[(101, 103)], inactive=[(101, 102)])
    original_dependencies = deepcopy(dependencies)
    original_blockings = deepcopy(blockings)

    analyze_graph(dependencies, blockings)

    assert dependencies == original_dependencies
    assert blockings == original_blockings


def test_result_is_json_compatible():
    pairs = [(101, 102), (101, 103), (102, 101)]
    result = analyze_graph(
        _dependencies([101, 102, 103], pairs),
        _blockings(active=pairs),
    )

    encoded = json.dumps(result, allow_nan=False)
    assert json.loads(encoded) == result
