import networkx as nx


MIN_DIRECTLY_BLOCKED = 2


def _build_graph(dependency_result: dict) -> nx.DiGraph:
    """Построение графа зависимостей."""
    graph = nx.DiGraph()
    graph.add_nodes_from(dependency_result["nodes"])
    for one_dependency in dependency_result["dependencies"]:
        source = one_dependency["source"]
        target = one_dependency["target"]
        if graph.has_node(source) and graph.has_node(target):
            graph.add_edge(source, target)
    return graph


def _collect_active_pairs(
    graph: nx.DiGraph,
    blocking_result: dict
) -> set[tuple[int, int]]:
    """Получение уникальных активных блокировок."""
    active_pairs = set()
    for one_blocking in blocking_result["blockings"]:
        blocker = one_blocking["blocker_id"]
        blocked = one_blocking["blocked_id"]
        if one_blocking["is_active"] and graph.has_edge(blocker, blocked):
            active_pairs.add((blocker, blocked))
    return active_pairs


def _describe_graph(
    graph: nx.DiGraph,
    active_pairs: set[tuple[int, int]]
) -> tuple[list[dict], list[dict], list[dict]]:
    """Анализ вершин, рёбер и поиск узких мест."""
    ...


def _find_cycles(graph: nx.DiGraph) -> list[list[int]]:
    """Поиск циклических зависимостей."""
    ...


def analyze_graph(
    dependency_result: dict,
    blocking_result: dict
) -> dict:
    """Основная функция модуля."""

    graph = _build_graph(dependency_result)

    active_pairs = _collect_active_pairs(
        graph,
        blocking_result
    )

    nodes, edges, bottlenecks = _describe_graph(
        graph,
        active_pairs
    )

    cycles = _find_cycles(graph)

    return {
        "nodes": nodes,
        "edges": edges,
        "cycles": cycles,
        "bottlenecks": bottlenecks,

        "metrics": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "cycle_count": len(cycles),
            "bottleneck_count": len(bottlenecks)
        }
    }
