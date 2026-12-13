import json
from pathlib import Path


def validate_dataset(dataset):
    if not isinstance(dataset, dict):
        raise ValueError(
            "The dataset must be a JSON object."
        )

    if "merge_requests" not in dataset:
        raise ValueError(
            "The dataset must contain merge_requests."
        )

    merge_requests = dataset["merge_requests"]

    if not isinstance(merge_requests, list):
        raise ValueError(
            "merge_requests must be a list."
        )

    for merge_request in merge_requests:
        if not isinstance(merge_request, dict):
            raise ValueError(
                "Each merge request must be an object."
            )


def parse_dataset_bytes(content):
    dataset = json.loads(content)

    validate_dataset(dataset)

    return dataset


def read_dataset_file(path):
    content = Path(path).read_bytes()

    return parse_dataset_bytes(content)