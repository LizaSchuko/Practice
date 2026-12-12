import networkx as nx
import math



MIN_DIRECTLY_BLOCKED = 2

def _validate_threshold(threshold_hours: float) -> None:
    """Проверка корректности временного порога."""
    if (
        isinstance(threshold_hours, bool)
        or not isinstance(threshold_hours, (int, float))
        or (isinstance(threshold_hours, float) and not math.isfinite(threshold_hours))
        or threshold_hours < 0
    ):
        raise ValueError("Порог должен быть конечным неотрицательным числом")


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
) -> dict[tuple[int, int], float | None]:
    """Получение уникальных активных блокировок и их длительностей."""
    active_pairs = {}

    for blocking in blocking_result["blockings"]:
        if not blocking["is_active"]:
            continue

        source = blocking["blocker_id"]
        target = blocking["blocked_id"]

        if not graph.has_edge(source, target):
            continue

        pair = (source, target)
        duration = blocking.get("duration_hours")

        if pair not in active_pairs:
            active_pairs[pair] = duration
        elif duration is not None:
            current_duration = active_pairs[pair]
            if current_duration is None or duration > current_duration:
                active_pairs[pair] = duration

    return active_pairs


def _describe_graph(
    graph: nx.DiGraph,
    active_pairs: dict[tuple[int, int], float | None]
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
    dataset: dict,
    dependency_result: dict,
    blocking_result: dict,
    threshold_hours: float
) -> dict:
    """Основная функция модуля."""
    _validate_threshold(threshold_hours)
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
