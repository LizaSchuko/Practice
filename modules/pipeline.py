"""Run the team algorithms against one normalized dataset."""

from modules.analysis_data import normalize_datetime
from modules.blocking import find_blocking
from modules.conflicts import find_conflicts, summarize_actor_conflicts
from modules.dataset_summary import analyze_dataset
from modules.dependencies import find_dependencies
from modules.graph_analysis import analyze_graph
from modules.recommendations import generate_recommendations
from modules.review_analysis import analyze_reviews

GITLAB_ANALYSIS_VERSION = 2


def run_analysis(data, as_of, threshold_hours):
    """Analyze normalized data at the given snapshot time."""
    as_of = normalize_datetime(as_of)
    if as_of is None:
        raise ValueError("An analysis snapshot time is required.")

    dependencies = find_dependencies(data, as_of)
    blocking = find_blocking(data, dependencies, threshold_hours, as_of)
    conflicts = find_conflicts(data, as_of)
    graph = analyze_graph(data, dependencies, blocking, threshold_hours)
    review = analyze_reviews(data, threshold_hours, as_of)

    result = {
        **analyze_dataset(data),
        "kind": "team_analysis",
        "parameters": {
            "as_of": as_of,
            "threshold_hours": threshold_hours,
        },
        "dependencies": dependencies,
        "blocking": blocking,
        "conflicts": conflicts,
        "actor_conflicts": summarize_actor_conflicts(data, conflicts),
        "graph": graph,
        "review": review,
        "normalization_warnings": data.get("normalization_warnings", []),
    }
    if isinstance(data.get("gitlab_import"), dict):
        mrs = data["merge_requests"]
        result["gitlab_analysis_version"] = GITLAB_ANALYSIS_VERSION
        result["gitlab_coverage"] = {
            "total_mrs": len(mrs),
            "missing_reviews": sum(mr.get("review_data_known") is False for mr in mrs),
            "missing_discussions": sum(mr.get("discussions_known") is False for mr in mrs),
            "missing_files": sum(mr.get("files_known") is False for mr in mrs),
            "incomplete_files": sum(mr.get("file_data_complete") is False or mr.get("files_known") is False for mr in mrs),
            "missing_completion": sum(
                (mr.get("state") == "closed" and not (mr.get("closed_at") or mr.get("merged_at")))
                or (mr.get("state") == "merged" and not mr.get("merged_at")) for mr in mrs
            ),
        }
    result["recommendations"] = generate_recommendations(result)
    return result
