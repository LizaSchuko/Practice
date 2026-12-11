import csv
import io
import json
import math
import unicodedata


_REPORTS = {
    "dependencies": ("dependencies", "dependencies"),
    "unresolved_references": ("dependencies", "unresolved_references"),
    "blockings": ("blocking", "blockings"),
    "conflicts": ("conflicts", "conflicts"),
    "actors": ("graph", "actor_nodes"),
    "actor_edges": ("graph", "actor_edges"),
    "actor_bottlenecks": ("graph", "actor_bottlenecks"),
    "reviews": ("review", "merge_requests"),
    "overdue_reviews": ("review", "overdue_reviews"),
    "recommendations": ("recommendations",),
}
_PRIMARY_FIELDS = {
    "dependencies": ("source", "target", "type", "evidence", "detected_at", "time_basis"),
    "unresolved_references": ("target", "reference", "evidence", "detected_at", "time_basis", "reason"),
}


def export_json(result: dict) -> bytes:
    return json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _safe_text(value):
    for char in value:
        if char.isspace() or unicodedata.category(char).startswith("C"):
            continue
        return "'" + value if char in "=+-@" else value
    return value


def _cell(value):
    if isinstance(value, str):
        return _safe_text(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("CSV cannot contain non-finite numbers")
    return value


def export_csv(result: dict, report: str) -> bytes:
    if not isinstance(report, str) or report not in _REPORTS:
        raise ValueError(f"Unknown CSV report: {report!r}")

    records = result
    for name in _REPORTS[report]:
        if not isinstance(records, dict) or name not in records:
            raise ValueError(f"Missing data for CSV report {report!r}: {name!r}")
        records = records[name]
    if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
        raise ValueError(f"CSV report {report!r} must contain a list of records")
    if not records:
        return b""

    keys = {key for row in records for key in row}
    if not keys or not all(isinstance(key, str) for key in keys):
        raise ValueError("CSV records must have string field names")
    primary = [key for key in _PRIMARY_FIELDS.get(report, ()) if key in keys]
    fields = primary + sorted(keys.difference(primary))
    headers = [_safe_text(key) for key in fields]
    if len(set(headers)) != len(headers):
        raise ValueError("CSV field names collide after formula escaping")
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(headers)
    writer.writerows([_cell(row.get(field)) for field in fields] for row in records)
    return output.getvalue().encode("utf-8-sig")
