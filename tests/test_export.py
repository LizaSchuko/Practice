import csv
import io
import json
from copy import deepcopy
from unittest import TestCase

from modules.export import export_csv, export_json


def _read(payload):
    return list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig")), delimiter=";"))


def test_json_round_trip_and_input_preservation():
    result = {"schema_version": 1, "parameters": {"threshold_hours": 48},
              "description": "Зависимость", "limitations": ["snapshot"]}
    original = deepcopy(result)
    payload = export_json(result)
    assert isinstance(payload, bytes)
    assert "Зависимость" in payload.decode("utf-8")
    assert json.loads(payload) == original == result
    for bad_number in (float("nan"), float("inf")):
        with TestCase().assertRaises(ValueError):
            export_json({"metric": bad_number})


def test_all_report_routes():
    result = {
        "dependencies": {"dependencies": [{"id": 1}], "unresolved_references": [{"id": 2}]},
        "blocking": {"blockings": [{"id": 3}]},
        "conflicts": {"conflicts": [{"id": 4}]},
        "graph": {"actor_nodes": [{"id": 5}], "actor_edges": [{"id": 6}],
                  "actor_bottlenecks": [{"id": 7}]},
        "review": {"merge_requests": [{"id": 8}], "overdue_reviews": [{"id": 9}]},
        "recommendations": [{"id": 10}],
    }
    original = deepcopy(result)
    for number, name in enumerate((
        "dependencies", "unresolved_references", "blockings", "conflicts", "actors",
        "actor_edges", "actor_bottlenecks", "reviews", "overdue_reviews", "recommendations",
    ), 1):
        assert _read(export_csv(result, name)) == [{"id": str(number)}]
    assert result == original


def test_csv_columns_format_and_formula_protection():
    text = 'Русский; "текст"\nСтрока'
    result = {"dependencies": {"dependencies": [
        {"evidence": text, "target": 9, "source": 1, "+heading": "\t=1", "hours": -2.5},
        {"source": 2, "target": 9, "late": [{"id": 3}], "hours": None,
         "evidence": "\ufeff @formula"},
    ]}}
    payload = export_csv(result, "dependencies")
    assert payload.startswith(b"\xef\xbb\xbf")
    assert payload.decode("utf-8-sig").splitlines()[0] == "source;target;evidence;'+heading;hours;late"
    first, second = _read(payload)
    assert first["evidence"] == text and first["'+heading"] == "'\t=1"
    assert first["hours"] == "-2.5"
    assert second["hours"] == second["'+heading"] == ""
    assert second["evidence"] == "'\ufeff @formula"
    assert json.loads(second["late"]) == [{"id": 3}]


def test_empty_csv_and_invalid_report_inputs():
    assert export_csv({"graph": {"actor_nodes": []}}, "actors") == b""
    for payload, name in (({}, "actors"), ({}, "missing"),
                          ({"graph": {"actor_nodes": {}}}, "actors")):
        with TestCase().assertRaises(ValueError):
            export_csv(payload, name)
