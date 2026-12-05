
import json
from copy import deepcopy

import pytest

from modules.analysis_data import (
    normalize_dataset,
    normalize_datetime,
    resolve_mr_reference,
    read_analysis_dataset
)


@pytest.fixture
def dataset():
    return {
        "users": [
            {
                "id": 10,
                "name": "AI Frontend",
                "actor_type": "ai_agent",
                "role": "Frontend"
            }
        ],
        "merge_requests": [
            {
                "id": 5001,
                "iid": 1,
                "project_id": 102,
                "author": {
                    "id": 10
                },
                "description": None,
                "state": "opened",
                "created_at": "2026-02-01T10:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "files": [
                    "src/auth.py",
                    "src/auth.py"
                ]
            }
        ],
        "discussions": [
            {
                "id": "disc1",
                "mr_iid": 1,
                "notes": [
                    {
                        "id": 1,
                        "body": "Depends on: !2",
                        "created_at": (
                            "2026-02-02T10:00:00Z"
                        )
                    }
                ]
            }
        ],
        "diffs": [
            {
                "mr_iid": 1,
                "file_path": "src/auth.py"
            }
        ]
    }


def test_normalize_author(dataset):
    result = normalize_dataset(dataset)

    mr = result["merge_requests"][0]

    assert mr["author_id"] == 10
    assert mr["author_name"] == "AI Frontend"
    assert mr["actor_type"] == "ai_agent"
    assert mr["actor_role"] == "Frontend"


def test_normalize_unknown_actor(dataset):
    dataset["users"] = []

    result = normalize_dataset(dataset)

    mr = result["merge_requests"][0]

    assert mr["author_id"] == 10
    assert mr["actor_type"] == "unknown"
    assert mr["actor_role"] is None


def test_normalize_files(dataset):
    result = normalize_dataset(dataset)

    mr = result["merge_requests"][0]

    assert mr["changed_files"] == [
        "src/auth.py"
    ]

    assert mr["files_known"] is True


def test_files_from_diffs(dataset):
    del dataset["merge_requests"][0]["files"]

    result = normalize_dataset(dataset)

    mr = result["merge_requests"][0]

    assert mr["changed_files"] == [
        "src/auth.py"
    ]

    assert mr["files_known"] is True


def test_attach_discussions(dataset):
    result = normalize_dataset(dataset)

    mr = result["merge_requests"][0]

    assert len(mr["notes"]) == 1

    assert mr["notes"][0]["body"] == (
        "Depends on: !2"
    )

    assert mr["notes"][0]["discussion_id"] == (
        "disc1"
    )


def test_normalize_date():
    result = normalize_datetime(
        "2026-02-01T13:00:00+03:00"
    )

    assert result == "2026-02-01T10:00:00Z"

    assert normalize_datetime(None) is None


def test_invalid_date():
    with pytest.raises(ValueError):
        normalize_datetime("invalid date")

    with pytest.raises(ValueError):
        normalize_datetime(
            "2026-02-01T13:00:00"
        )


def test_original_dataset_unchanged(dataset):
    original = deepcopy(dataset)

    normalize_dataset(dataset)

    assert dataset == original


def test_duplicate_mr_id(dataset):
    dataset["merge_requests"].append(
        deepcopy(
            dataset["merge_requests"][0]
        )
    )

    with pytest.raises(ValueError):
        normalize_dataset(dataset)


def test_reference_resolution():
    merge_requests = [
        {
            "id": 5001,
            "iid": 1,
            "project_id": 101
        },
        {
            "id": 5002,
            "iid": 1,
            "project_id": 102
        },
        {
            "id": 5003,
            "iid": 2,
            "project_id": 103
        }
    ]

    result = resolve_mr_reference(
        merge_requests,
        1,
        102
    )

    assert result["id"] == 5002

    assert resolve_mr_reference(
        merge_requests,
        1
    ) is None

    result = resolve_mr_reference(
        merge_requests,
        2,
        101
    )

    assert result["id"] == 5003

    assert resolve_mr_reference(
        merge_requests,
        999
    ) is None


def test_ambiguous_discussion(dataset):
    second_mr = deepcopy(
        dataset["merge_requests"][0]
    )

    second_mr["id"] = 5002
    second_mr["project_id"] = 103

    dataset["merge_requests"].append(
        second_mr
    )

    result = normalize_dataset(dataset)

    assert all(
        not mr["notes"]
        for mr in result["merge_requests"]
    )

    assert result["normalization_warnings"]


def test_json_serialization(dataset):
    result = normalize_dataset(dataset)

    serialized = json.dumps(
        result,
        ensure_ascii=False,
        allow_nan=False
    )

    assert isinstance(serialized, str)

    assert result["analysis_schema_version"] == 1


def test_real_dataset():
    result = read_analysis_dataset()

    assert len(result["merge_requests"]) == 240
    assert len(result["users"]) == 16
    assert len(result["projects"]) == 7

    for mr in result["merge_requests"]:
        assert "author_id" in mr
        assert "actor_type" in mr
        assert "actor_role" in mr
        assert "changed_files" in mr
        assert "notes" in mr

    json.dumps(result, allow_nan=False)
