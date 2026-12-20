import math

import networkx as nx


VALID_ACTOR_TYPES = {"human", "ai_agent", "unknown"}

def _validate_threshold(threshold_hours: float) -> None:
    """Проверка корректности временного порога."""
    if (
        isinstance(threshold_hours, bool)
        or not isinstance(threshold_hours, (int, float))
        or (isinstance(threshold_hours, float) and not math.isfinite(threshold_hours))
        or threshold_hours < 0
    ):
        raise ValueError("Порог должен быть конечным неотрицательным числом")


def _get_mr_authors(dataset: dict) -> dict[int, int]:
    """Сопоставление идентификаторов MR с идентификаторами авторов."""
    mr_authors = {}

    for mr in dataset["merge_requests"]:
        mr_id = mr.get("id")
        author_id = mr.get("author_id")

        if mr_id is None or author_id is None:
            continue

        mr_authors[mr_id] = author_id

    return mr_authors


def _build_actor_graph(
    dataset: dict,
    active_pairs: dict[tuple[int, int], float | None]
) -> nx.DiGraph:
    """Построение ориентированного графа акторов."""
    actor_graph = nx.DiGraph()
    mr_authors = _get_mr_authors(dataset)

    for user in dataset["users"]:
        actor_id = user.get("id")

        if actor_id is None:
            continue

        actor_type = user.get("actor_type")
        if actor_type not in VALID_ACTOR_TYPES:
            actor_type = "unknown"

        actor_graph.add_node(
            actor_id,
            name=user.get("name"),
            actor_type=actor_type,
            role=user.get("role")
        )

    for author_id in mr_authors.values():
        if not actor_graph.has_node(author_id):
            actor_graph.add_node(
                author_id,
                name=None,
                actor_type="unknown",
                role=None
            )

    for (blocker_id, blocked_id), duration in sorted(active_pairs.items()):
        source = mr_authors.get(blocker_id)
        target = mr_authors.get(blocked_id)

        if source is None or target is None or source == target:
            continue

        if not actor_graph.has_edge(source, target):
            actor_graph.add_edge(source, target, mr_pairs=[])

        actor_graph.edges[source, target]["mr_pairs"].append({
            "blocker_id": blocker_id,
            "blocked_id": blocked_id,
            "duration_hours": duration
        })

    return actor_graph


def _describe_actor_graph(
    actor_graph: nx.DiGraph,
    threshold_hours: float
) -> tuple[list[dict], list[dict], list[dict]]:
    """Расчёт характеристик графа акторов и поиск узких мест."""
    actor_nodes = []
    actor_edges = []
    actor_bottlenecks = []

    for actor_id in sorted(actor_graph.nodes):
        attributes = actor_graph.nodes[actor_id]

        blocked_actor_ids = []
        mr_ids = set()
        active_blocking_count = 0
        threshold_exceeded_count = 0
        max_blocking_hours = None

        for target in sorted(actor_graph.successors(actor_id)):
            mr_pairs = actor_graph.edges[actor_id, target]["mr_pairs"]

            blocked_actor_ids.append(target)
            active_blocking_count += len(mr_pairs)

            edge_max_hours = None
            edge_exceeded_count = 0

            for pair in mr_pairs:
                mr_ids.add(pair["blocker_id"])
                mr_ids.add(pair["blocked_id"])

                duration = pair["duration_hours"]

                if duration is None:
                    continue

                if edge_max_hours is None or duration > edge_max_hours:
                    edge_max_hours = duration

                if duration > threshold_hours:
                    edge_exceeded_count += 1

            threshold_exceeded_count += edge_exceeded_count

            if edge_max_hours is not None:
                if max_blocking_hours is None or edge_max_hours > max_blocking_hours:
                    max_blocking_hours = edge_max_hours

            actor_edges.append({
                "source": actor_id,
                "target": target,
                "active_blocking_count": len(mr_pairs),
                "max_blocking_hours": edge_max_hours,
                "threshold_exceeded_count": edge_exceeded_count,
                "mr_pairs": mr_pairs
            })

        is_bottleneck = threshold_exceeded_count > 0

        actor_nodes.append({
            "actor_id": actor_id,
            "name": attributes["name"],
            "actor_type": attributes["actor_type"],
            "role": attributes["role"],
            "is_blocked": actor_graph.in_degree(actor_id) > 0,
            "is_bottleneck": is_bottleneck,
            "in_degree": actor_graph.in_degree(actor_id),
            "out_degree": actor_graph.out_degree(actor_id),
            "blocked_actor_count": len(blocked_actor_ids),
            "active_blocking_count": active_blocking_count,
            "max_blocking_hours": max_blocking_hours
        })

        if is_bottleneck:
            actor_bottlenecks.append({
                "actor_id": actor_id,
                "blocked_actor_ids": blocked_actor_ids,
                "blocked_actor_count": len(blocked_actor_ids),
                "active_blocking_count": active_blocking_count,
                "threshold_exceeded_count": threshold_exceeded_count,
                "max_blocking_hours": max_blocking_hours,
                "threshold_hours": threshold_hours,
                "mr_ids": sorted(mr_ids)
            })

    return actor_nodes, actor_edges, actor_bottlenecks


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


def _get_dependency_metrics(
    graph: nx.DiGraph,
    node: int
) -> dict:
    """Расчёт прямых и косвенных зависимостей MR."""
    direct = set(graph.successors(node))
    direct.discard(node)

    reachable = nx.descendants(graph, node)

    return {
        "directly_dependent_count": len(direct),
        "transitively_dependent_count": len(reachable),
        "indirectly_dependent_count": len(reachable - direct),
        "transitively_dependent_ids": sorted(reachable)
    }


def _describe_graph(
    graph: nx.DiGraph,
    active_pairs: dict[tuple[int, int], float | None],
    threshold_hours: float
) -> tuple[list[dict], list[dict], list[dict]]:
    """Анализ вершин, рёбер и поиск узких мест среди MR."""
    nodes = []
    edges = []
    bottlenecks = []

    blocked_nodes = set()
    blocked_counts = {}
    bottleneck_ids = set()

    for (source, target), duration in active_pairs.items():
        blocked_nodes.add(target)

        if source == target:
            continue

        blocked_counts[source] = blocked_counts.get(source, 0) + 1

        if duration is not None and duration > threshold_hours:
            bottleneck_ids.add(source)

    for node in sorted(graph.nodes):
        blocked_count = blocked_counts.get(node, 0)
        is_bottleneck = node in bottleneck_ids

        dependency_metrics = _get_dependency_metrics(graph, node)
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
            "out_degree": graph.out_degree(node),
            "directly_blocked_count": blocked_count,
            **dependency_metrics
        })

    for source, target in sorted(graph.edges):
        edges.append({
            "source": source,
            "target": target,
            "is_blocking": (source, target) in active_pairs
        })

    return nodes, edges, bottlenecks


MAX_DEPENDENCY_CYCLES = 5_000


def _find_cycles(graph: nx.DiGraph) -> list[list[int]]:
    """Поиск циклических зависимостей."""
    cycles = []
    for cycle in nx.simple_cycles(graph):
        if len(cycles) >= MAX_DEPENDENCY_CYCLES:
            raise ValueError(f"More than {MAX_DEPENDENCY_CYCLES:,} dependency cycles. Choose a smaller dataset or shorter period.")
        min_id = min(cycle)
        min_index = cycle.index(min_id)
        normalized_cycle = cycle[min_index:] + cycle[:min_index]
        cycles.append(normalized_cycle)
    return sorted(cycles)


def _find_cyclic_components(graph: nx.DiGraph) -> list[list[int]]:
    """Поиск компонент сильной связности, содержащих циклы."""
    components = []

    for component in nx.strongly_connected_components(graph):
        if len(component) == 1:
            node = next(iter(component))

            if not graph.has_edge(node, node):
                continue

        components.append(sorted(component))

    return sorted(components)


def analyze_graph(
    dataset: dict,
    dependency_result: dict,
    blocking_result: dict,
    threshold_hours: float
) -> dict:
    """Анализ графов зависимостей MR и акторов."""
    _validate_threshold(threshold_hours)

    graph = _build_graph(dependency_result)

    active_pairs = _collect_active_pairs(
        graph,
        blocking_result
    )

    nodes, edges, bottlenecks = _describe_graph(
        graph,
        active_pairs,
        threshold_hours
    )

    cycles = _find_cycles(graph)

    cyclic_components = _find_cyclic_components(graph)

    actor_graph = _build_actor_graph(
        dataset,
        active_pairs
    )

    actor_nodes, actor_edges, actor_bottlenecks = _describe_actor_graph(
        actor_graph,
        threshold_hours
    )

    blocked_actor_count = sum(
        node["is_blocked"] for node in actor_nodes
    )

    return {
        "nodes": nodes,
        "edges": edges,
        "cycles": cycles,
        "cyclic_components": cyclic_components,
        "bottlenecks": bottlenecks,
        "actor_nodes": actor_nodes,
        "actor_edges": actor_edges,
        "actor_bottlenecks": actor_bottlenecks,

        "metrics": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "cycle_count": len(cycles),
            "bottleneck_count": len(bottlenecks),
            "actor_count": len(actor_nodes),
            "actor_edge_count": len(actor_edges),
            "actor_bottleneck_count": len(actor_bottlenecks),
            "blocked_actor_count": blocked_actor_count
        }
    }



