import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import mean, median

_TYPES = ("human", "ai_agent", "unknown")


def _date(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("A timezone is required")
    return parsed.astimezone(timezone.utc)


def _stamp(date):
    return date.isoformat().replace("+00:00", "Z") if date is not None else None


def _actor_type(value):
    return value if value in _TYPES else "unknown"


def _classify(mr, cutoff, threshold, warnings):
    dates = {}
    invalid = set()
    mr_id = mr["id"]
    for field in ("created_at", "closed_at", "merged_at", "first_review_at"):
        value = mr.get(field)
        try:
            dates[field] = _date(value) if value is not None else None
        except (AttributeError, ValueError, OverflowError):
            dates[field] = None
            invalid.add(field)

    created = dates["created_at"]
    if created is not None and created > cutoff:
        return None

    merged, closed = dates["merged_at"], dates["closed_at"]
    review = dates["first_review_at"]
    if review is not None and review > cutoff:
        review = None
    end = merged or closed
    status = "unknown"
    state = "unknown"
    issue = None
    if created is None or invalid.intersection(("closed_at", "merged_at")):
        issue = ("invalid_state_dates", "MR lifecycle dates are missing or invalid")
    elif any(date < created for date in (merged, closed) if date is not None):
        issue = ("invalid_state_dates", "MR completion precedes creation")
    elif (mr.get("state") == "merged" and merged is None) or (
        mr.get("state") == "closed" and closed is None and merged is None
    ):
        issue = ("invalid_state_dates", "Source state has no corresponding completion date")
    elif mr.get("state") == "opened" and end is not None and end <= cutoff:
        issue = ("invalid_state_dates", "Open state contradicts a recorded completion")
    else:
        state = "opened"
        if merged is not None and merged <= cutoff:
            state = "merged"
        elif closed is not None and closed <= cutoff:
            state = "closed"
        if "first_review_at" in invalid or (
            review is not None and (review < created or (end is not None and review > end))
        ):
            issue = ("invalid_review_date", "Review timestamp is invalid or outside the MR lifecycle")
        elif mr.get("review_data_known") is False:
            issue = ("review_data_unavailable", "Review comments were not available during import")
        elif review is not None:
            status = "reviewed"
        else:
            status = "waiting" if state == "opened" else "finished_without_review"

    if issue is not None:
        warnings.append({"mr_id": mr_id, "type": issue[0], "message": issue[1]})

    reviewed = (review - created).total_seconds() / 3600 if status == "reviewed" else None
    waiting = (cutoff - created).total_seconds() / 3600 if status == "waiting" else None
    exceeded = None if status == "unknown" else waiting is not None and waiting > threshold
    return {
        "mr_id": mr_id, "project_id": mr.get("project_id"), "author_id": mr.get("author_id"),
        "actor_type": _actor_type(mr.get("actor_type")),
        "state_as_of": state, "review_status": status, "created_at": _stamp(created),
        "first_review_at": _stamp(review),
        "time_to_review_hours": reviewed, "waiting_hours": waiting, "threshold_exceeded": exceeded,
    }


def _summarize(rows):
    counts = Counter(row["review_status"] for row in rows)
    review = [row["time_to_review_hours"] for row in rows if row["time_to_review_hours"] is not None]
    waiting = [row["waiting_hours"] for row in rows if row["waiting_hours"] is not None]
    overdue = [row["mr_id"] for row in rows if row["threshold_exceeded"] is True]
    return {
        "metrics": {
            "total_mrs": len(rows),
            "reviewed_mrs": counts["reviewed"],
            "waiting_mrs": counts["waiting"],
            "finished_without_review_mrs": counts["finished_without_review"],
            "unknown_review_mrs": counts["unknown"],
            "overdue_review_mrs": len(overdue),
            "average_review_hours": mean(review) if review else None,
            "median_review_hours": median(review) if review else None,
            "min_review_hours": min(review, default=None),
            "max_review_hours": max(review, default=None),
            "average_waiting_hours": mean(waiting) if waiting else None,
            "max_waiting_hours": max(waiting, default=None),
            "review_coverage_percent": 100 * counts["reviewed"] / len(rows) if rows else None,
        },
        "mr_ids": [row["mr_id"] for row in rows],
        "overdue_mr_ids": overdue,
    }


def _ordered_ids(groups, known):
    return sorted(groups.keys() | known.keys(), key=lambda key: (key is None, key))


def analyze_reviews(dataset: dict, threshold_hours: float, as_of: str) -> dict:
    if type(threshold_hours) not in (int, float) or threshold_hours < 0 or (
        isinstance(threshold_hours, float) and not math.isfinite(threshold_hours)
    ):
        raise ValueError("threshold_hours must be a finite nonnegative number")
    try:
        cutoff = _date(as_of)
    except (AttributeError, ValueError, OverflowError) as error:
        raise ValueError("as_of must be a timezone-aware ISO 8601 date") from error

    projects = {project["id"]: project for project in dataset.get("projects", [])}
    users = {user["id"]: user for user in dataset.get("users", [])}
    by_project, by_actor, by_type = defaultdict(list), defaultdict(list), defaultdict(list)
    metadata = {}
    warnings = []
    rows = []
    for mr in sorted(dataset.get("merge_requests", []), key=lambda mr: mr["id"]):
        row = _classify(mr, cutoff, threshold_hours, warnings)
        if row is None:
            continue
        author = row["author_id"]
        user = users.get(author, {})
        actor_type = _actor_type(mr.get("actor_type", user.get("actor_type")))
        if author is None:
            actor_type = "unknown"
        row["actor_type"] = actor_type
        metadata.setdefault(author, (mr.get("author_name"), actor_type, mr.get("actor_role")))
        rows.append(row)
        by_project[row["project_id"]].append(row)
        by_actor[author].append(row)
        by_type[actor_type].append(row)

    actor_groups = []
    for author in _ordered_ids(by_actor, users):
        user = users.get(author, {})
        name, kind, role = metadata.get(author, (None, "unknown", None))
        actor_groups.append({
            "actor_id": author,
            "actor_name": user.get("name", name),
            "actor_type": _actor_type(user.get("actor_type", kind)),
            "actor_role": user.get("role", role),
            **_summarize(by_actor[author]),
        })

    return {
        "metrics": _summarize(rows)["metrics"],
        "merge_requests": rows,
        "by_project": [
            {"project_id": project_id,
             "project_path": projects.get(project_id, {}).get("path_with_namespace"),
             **_summarize(by_project[project_id])}
            for project_id in _ordered_ids(by_project, projects)
        ],
        "by_actor": actor_groups,
        "by_actor_type": [{"actor_type": kind, **_summarize(by_type[kind])} for kind in _TYPES],
        "overdue_reviews": sorted(
            (row for row in rows if row["threshold_exceeded"] is True),
            key=lambda row: (-row["waiting_hours"], row["mr_id"]),
        ),
        "warnings": warnings,
    }

