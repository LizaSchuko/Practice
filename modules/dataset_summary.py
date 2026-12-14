from collections import Counter


def analyze_dataset(dataset):
    merge_requests = dataset["merge_requests"]

    status_counts = Counter(
        str(mr.get("state") or "unknown")
        for mr in merge_requests
    )

    return {
        "kind": "dataset_summary",
        "merge_requests": len(merge_requests),
        "status_counts": dict(status_counts),
        "data_sections": len(dataset)
    }