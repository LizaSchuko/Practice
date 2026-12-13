
import json

import pytest

from modules.data_loader import (
    parse_dataset_bytes,
    read_dataset_file
)


def test_valid_dataset():
    dataset = {
        "merge_requests": [
            {"id": 1, "state": "opened"}
        ],
        "projects": [],
        "users": []
    }

    content = json.dumps(dataset).encode("utf-8")

    assert parse_dataset_bytes(content) == dataset


def test_invalid_json():
    with pytest.raises(ValueError):
        parse_dataset_bytes(b"invalid json")


def test_invalid_root_type():
    with pytest.raises(ValueError):
        parse_dataset_bytes(b"[]")


def test_missing_merge_requests():
    with pytest.raises(ValueError):
        parse_dataset_bytes(b'{"projects": []}')


def test_invalid_merge_requests_type():
    with pytest.raises(ValueError):
        parse_dataset_bytes(
            b'{"merge_requests": {}}'
        )


def test_invalid_merge_request():
    with pytest.raises(ValueError):
        parse_dataset_bytes(
            b'{"merge_requests": [123]}'
        )


def test_empty_merge_requests():
    dataset = parse_dataset_bytes(
        b'{"merge_requests": []}'
    )

    assert dataset["merge_requests"] == []


def test_read_dataset_file(tmp_path):
    path = tmp_path / "dataset.json"

    path.write_text(
        '{"merge_requests": []}',
        encoding="utf-8"
    )

    dataset = read_dataset_file(path)

    assert dataset["merge_requests"] == []
