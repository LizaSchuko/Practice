
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from modules.data_loader import read_dataset_file


DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "dataset.json"
)

SCHEMA_VERSION = 1

ACTOR_TYPES = {
    "human",
    "ai_agent",
    "unknown"
}

DATE_FIELDS = (
    "created_at",
    "updated_at",
    "merged_at",
    "closed_at",
    "first_review_at"
)


def normalize_datetime(value):
    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(
            "Date must be an ISO 8601 string."
        )

    try:
        date = datetime.fromisoformat(value)

    except ValueError as error:
        raise ValueError(
            f"Invalid date: {value}"
        ) from error

    if date.tzinfo is None:
        raise ValueError(
            "Date must contain a timezone."
        )

    return date.astimezone(
        timezone.utc
    ).isoformat().replace("+00:00", "Z")


def get_collection(dataset, name):
    records = dataset.get(name, [])

    if not isinstance(records, list):
        raise ValueError(
            f"{name} must be a list."
        )

    if not all(
        isinstance(record, dict)
        for record in records
    ):
        raise ValueError(
            f"{name} must contain dictionaries."
        )

    return records


def require_id(record, field):
    value = record.get(field)

    if type(value) is not int:
        raise ValueError(
            f"{field} must be an integer."
        )

    return value


def build_mr_indexes(merge_requests):
    by_id = {}
    by_iid = defaultdict(list)
    by_project_iid = {}

    for mr in merge_requests:
        mr_id = require_id(mr, "id")
        iid = require_id(mr, "iid")
        project_id = require_id(
            mr,
            "project_id"
        )

        project_key = (project_id, iid)

        if mr_id in by_id:
            raise ValueError(
                f"Duplicate MR ID: {mr_id}"
            )

        if project_key in by_project_iid:
            raise ValueError(
                f"Duplicate project IID: {project_key}"
            )

        by_id[mr_id] = mr
        by_iid[iid].append(mr)
        by_project_iid[project_key] = mr

    return by_id, by_iid, by_project_iid


def resolve_mr_reference(
    merge_requests,
    iid,
    project_id=None
):
    if project_id is not None:
        matches = [
            mr for mr in merge_requests
            if mr["iid"] == iid
            and mr["project_id"] == project_id
        ]

        if len(matches) == 1:
            return matches[0]

        if len(matches) > 1:
            return None

    matches = [
        mr for mr in merge_requests
        if mr["iid"] == iid
    ]

    if len(matches) == 1:
        return matches[0]

    return None


def resolve_related_mr(
    record,
    by_id,
    by_iid,
    by_project_iid
):
    mr_id = record.get("mr_id")
    iid = record.get("mr_iid")
    project_id = record.get("project_id")

    if mr_id is not None:
        return by_id.get(mr_id)

    if project_id is not None:
        return by_project_iid.get(
            (project_id, iid)
        )

    matches = by_iid.get(iid, [])

    if len(matches) == 1:
        return matches[0]

    return None


def normalize_actor(user):
    actor_type = user.get("actor_type")

    if actor_type not in ACTOR_TYPES:
        actor_type = "unknown"

    user["actor_type"] = actor_type

    return user


def normalize_merge_request(mr, users_by_id):
    author = mr.get("author")

    if author is None:
        author = {}

    if not isinstance(author, dict):
        raise ValueError(
            "MR author must be a dictionary."
        )

    author_id = author.get(
        "id",
        mr.get("author_id")
    )

    if (
        author_id is not None
        and type(author_id) is not int
    ):
        raise ValueError(
            "Author ID must be an integer."
        )

    actor = users_by_id.get(
        author_id,
        {}
    )

    mr["author_id"] = author_id

    mr["author_name"] = actor.get(
        "name"
    ) or author.get("name")

    mr["actor_type"] = actor.get(
        "actor_type",
        "unknown"
    )

    mr["actor_role"] = actor.get(
        "role"
    )

    mr["description"] = (
        mr.get("description") or ""
    )

    if not isinstance(
        mr["description"],
        str
    ):
        raise ValueError(
            "MR description must be a string."
        )

    labels = mr.get("labels") or []

    if not isinstance(labels, list) or not all(
        isinstance(label, str)
        for label in labels
    ):
        raise ValueError(
            "MR labels must be a list of strings."
        )

    mr["labels"] = labels

    for field in DATE_FIELDS:
        mr[field] = normalize_datetime(
            mr.get(field)
        )

    if mr["created_at"] is None:
        raise ValueError(
            "MR created_at is required."
        )

    mr.setdefault("target_branch", None)

    files = mr.get("files")

    if files is None:
        files = mr.get("changed_files")

    if files is not None:
        if not isinstance(files, list) or not all(
            isinstance(path, str)
            for path in files
        ):
            raise ValueError(
                "MR files must be a list of strings."
            )

    mr["files_known"] = files is not None

    mr["changed_files"] = sorted(
        set(files or [])
    )

    mr["notes"] = []

    return mr


def normalize_dataset(dataset):
    if not isinstance(dataset, dict):
        raise ValueError(
            "Dataset must be a dictionary."
        )

    if "merge_requests" not in dataset:
        raise ValueError(
            "Dataset must contain merge_requests."
        )

    data = deepcopy(dataset)

    collection_names = (
        "users",
        "projects",
        "merge_requests",
        "discussions",
        "diffs",
        "pipelines",
        "releases"
    )

    for name in collection_names:
        data[name] = get_collection(
            data,
            name
        )

    users_by_id = {}

    for user in data["users"]:
        user_id = require_id(
            user,
            "id"
        )

        if user_id in users_by_id:
            raise ValueError(
                f"Duplicate user ID: {user_id}"
            )

        users_by_id[user_id] = (
            normalize_actor(user)
        )

    merge_requests = data["merge_requests"]

    by_id, by_iid, by_project_iid = (
        build_mr_indexes(merge_requests)
    )

    for mr in merge_requests:
        normalize_merge_request(
            mr,
            users_by_id
        )

    warnings = []

    for discussion in data["discussions"]:
        mr = resolve_related_mr(
            discussion,
            by_id,
            by_iid,
            by_project_iid
        )

        if mr is None:
            warnings.append(
                "Unresolved discussion: "
                f"{discussion.get('id')}"
            )

            continue

        for note in get_collection(
            discussion,
            "notes"
        ):
            note = deepcopy(note)

            note["created_at"] = (
                normalize_datetime(
                    note.get("created_at")
                )
            )

            note["discussion_id"] = (
                discussion.get("id")
            )

            mr["notes"].append(note)

    diff_files = defaultdict(set)

    for diff in data["diffs"]:
        mr = resolve_related_mr(
            diff,
            by_id,
            by_iid,
            by_project_iid
        )

        if mr is None:
            warnings.append(
                "Unresolved diff: "
                f"{diff.get('mr_iid')}"
            )

            continue

        path = diff.get("file_path")

        if isinstance(path, str) and path:
            diff_files[mr["id"]].add(path)

    for mr in merge_requests:
        if not mr["files_known"]:
            paths = diff_files.get(mr["id"])

            if paths:
                mr["changed_files"] = sorted(
                    paths
                )

                mr["files_known"] = True

        mr["notes"].sort(
            key=lambda note: (
                note.get("created_at") or ""
            )
        )

    data["analysis_schema_version"] = (
        SCHEMA_VERSION
    )

    data["normalization_warnings"] = (
        warnings
    )

    return data


def read_analysis_dataset(path=DATASET_PATH):
    dataset = read_dataset_file(path)

    return normalize_dataset(dataset)
