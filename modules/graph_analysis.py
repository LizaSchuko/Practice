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
    edges, nodes, bottlenecks = [], [], []
    blocked_nodes = set()
    blocked_counts = {}
    for source, target in active_pairs:
        if source != target:
            blocked_counts[source] = blocked_counts.get(source, 0) + 1
        blocked_nodes.add(target)
    for node in sorted(graph.nodes):
        blocked_count = blocked_counts.get(node, 0)
        is_bottleneck = blocked_count >= MIN_DIRECTLY_BLOCKED
        if is_bottleneck:
            bottlenecks.append({
                "mr_id": node,
                "directly_blocked_count": blocked_count
            })
        nodes.append({
            "id": node,
            "is_blocked": node in blocked_nodes,
            "is_bottleneck": is_bottleneck,
            "in_degree": graph.in_degree(node),
            "out_degree": graph.out_degree(node)
        })
    for source, target in sorted(graph.edges):
        edges.append({
            "source": source,
            "target": target,
            "is_blocking": (source, target) in active_pairs
        })
    return nodes, edges, bottlenecks


def _find_cycles(graph: nx.DiGraph) -> list[list[int]]:
    """Поиск циклических зависимостей."""
    cycles = []
    for cycle in nx.simple_cycles(graph):
        min_id = min(cycle)
        min_index = cycle.index(min_id)
        normalized_cycle = cycle[min_index:] + cycle[:min_index]
        cycles.append(normalized_cycle)
    return sorted(cycles)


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
