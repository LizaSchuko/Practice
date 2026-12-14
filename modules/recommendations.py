import json
import math
from copy import deepcopy


_RULES = {
    "actor_bottleneck": ("bottleneck", "high", "Review blocking workload",
                         "Consider prioritizing blocking work and reviewing workload distribution."),
    "overdue_blocking": ("blocking", "high", "Prioritize blocking MR",
                           "An active dependency exceeds the configured threshold."),
    "dependency_cycle": ("cycle", "high", "Review dependency cycle",
                         "Check the dependency structure and proposed order of work."),
    "parallel_file_changes": ("conflict", "medium", "Coordinate parallel file changes",
                              "Discuss overlapping file changes before merging."),
    "overdue_review": ("review", "medium", "Review the pending MR",
                       "Consider arranging a first review for this merge request."),
    "unresolved_dependency": ("data_quality", "info", "Check dependency reference",
                              "Verify the dependency reference."),
    "blocked_without_reference": ("data_quality", "info", "Identify the blocking MR",
                                  "Specify the merge request that blocks this work."),
    "unknown_actor_type": ("data_quality", "info", "Check actor classification",
                          "Verify the explicit actor type in the source data."),
    "review_data_warning": ("data_quality", "info", "Check review data",
                            "Inspect the recorded lifecycle or review timestamps."),
    "unknown_comment_date": ("data_quality", "info", "Check dependency comment date",
                             "Verify the comment timestamp before using it as historical evidence."),
}
_ACTIONS = {
    "not_found": "Check the referenced merge request IID.",
    "ambiguous_reference": "Specify a project path to disambiguate the reference.",
    "project_not_found": "Check the referenced project path.",
    "self_reference": "Remove or correct the self-reference.",
    "not_created_as_of": "Check whether the reference applies at the analysis date.",
    "invalid_reference": "Correct the dependency reference syntax.",
}
_SEVERITY = {"high": 0, "medium": 1, "info": 2}


def _records(result, section, key):
    group = result.get(section)
    if not isinstance(group, dict):
        return ()
    records = group.get(key)
    return records if isinstance(records, list) else ()


def _ids(values):
    return sorted({value for value in values if type(value) is int})


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _duration(value):
    return type(value) in (int, float) and value >= 0 and (
        isinstance(value, int) or math.isfinite(value)
    )


def _canonical_cycle(cycle):
    vertices = cycle[:-1] if len(cycle) > 1 and cycle[0] == cycle[-1] else cycle
    return min(tuple(vertices[index:] + vertices[:index]) for index in range(len(vertices)))


def generate_recommendations(result: dict) -> list:
    recommendations = []
    seen = set()
    parameters = result.get("parameters")
    threshold = parameters.get("threshold_hours") if isinstance(parameters, dict) else None

    def add(rule, actors, mrs, evidence, identity=(), message=None):
        actors, mrs = _ids(actors), _ids(mrs)
        if not actors and not mrs:
            return
        try:
            _json(evidence)
        except (ValueError, TypeError):
            return
        key = (rule, tuple(actors), tuple(mrs), *identity)
        if key in seen:
            return
        seen.add(key)
        category, severity, title, default_message = _RULES[rule]
        recommendations.append({
            "rule_id": rule, "category": category, "severity": severity, "title": title,
            "message": message or default_message, "actor_ids": actors, "mr_ids": mrs,
            "evidence": deepcopy(evidence),
        })

    def records(section, name):
        return (row for row in _records(result, section, name) if isinstance(row, dict))

    for row in records("graph", "actor_bottlenecks"):
        mr_ids = row.get("mr_ids")
        evidence = dict(row)
        if _duration(threshold):
            evidence.setdefault("threshold_hours", threshold)
        add("actor_bottleneck", [row.get("actor_id")],
            mr_ids if isinstance(mr_ids, list) else [], evidence)

    for row in records("blocking", "blockings"):
        if row.get("is_active") is True and row.get("threshold_exceeded") is True and _duration(
            row.get("duration_hours")
        ):
            blocker, blocked = row.get("blocker_id"), row.get("blocked_id")
            if type(blocker) is not int or type(blocked) is not int:
                continue
            evidence = dict(row)
            if _duration(threshold):
                evidence.setdefault("threshold_hours", threshold)
            add("overdue_blocking", [row.get("blocker_actor_id"), row.get("blocked_actor_id")],
                [blocker, blocked], evidence, (blocker, blocked))

    for cycle in _records(result, "graph", "cycles"):
        if isinstance(cycle, list) and len(cycle) >= 2 and all(type(mr) is int for mr in cycle):
            add("dependency_cycle", [], cycle, {"cycle": cycle}, (_canonical_cycle(cycle),))

    for row in records("conflicts", "conflicts"):
        if row.get("is_active") is True:
            add("parallel_file_changes", [row.get("actor_a_id"), row.get("actor_b_id")],
                [row.get("mr_a_id"), row.get("mr_b_id")], row)

    for row in records("review", "overdue_reviews"):
        if _duration(row.get("waiting_hours")):
            evidence = dict(row)
            if _duration(threshold):
                evidence.setdefault("threshold_hours", threshold)
            add("overdue_review", [], [row.get("mr_id")], evidence)

    for row in records("dependencies", "unresolved_references"):
        reference, reason = row.get("reference"), row.get("reason")
        if isinstance(reference, str) and isinstance(reason, (str, type(None))):
            add("unresolved_dependency", [], [row.get("target")], row, (reference, reason),
                _ACTIONS.get(reason))

    for row in records("dependencies", "diagnostics"):
        if row.get("type") == "blocked_without_reference":
            add("blocked_without_reference", [], [row.get("mr_id")], row)

    for row in records("dependencies", "warnings"):
        if row.get("type") == "unknown_comment_date":
            add("unknown_comment_date", [], [row.get("target")], row,
                (_json([row.get("note_id"), row.get("evidence")]),))

    for row in records("graph", "actor_nodes"):
        if row.get("actor_type") == "unknown":
            add("unknown_actor_type", [row.get("actor_id")], [], row)

    for row in records("review", "warnings"):
        kind, message = row.get("type"), row.get("message")
        if isinstance(kind, str) and isinstance(message, str):
            add("review_data_warning", [], [row.get("mr_id")], row, (kind, message))

    return sorted(recommendations, key=lambda row: (
        _SEVERITY[row["severity"]], row["category"], row["rule_id"],
        row["actor_ids"], row["mr_ids"], _json(row["evidence"]),
    ))
