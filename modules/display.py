"""Readable UI labels without changing the saved analytical data."""

STATUS_LABELS = {
    "active": "Active",
    "closed_unmerged": "Blocker closed without merge",
    "inactive": "Inactive",
    "unknown": "Unknown",
    "opened": "Open",
    "open": "Open",
    "merged": "Merged",
    "closed": "Closed",
    "locked": "Locked",
}

HOUR_FIELDS = {"duration_hours", "overlap_hours", "waiting_hours"}


def status_label(status):
    value = str(status or "unknown")
    return STATUS_LABELS.get(value, value.replace("_", " ").capitalize())


def rounded_hours(value):
    return None if value is None else round(value, 4)


def format_hours(value):
    return "Unknown" if value is None else f"{value:,.4f} h"


def risk_table_rows(rows, fields):
    """Use rounded numbers and readable statuses only in the displayed copy."""
    return [
        {
            label: (
                status_label(row.get(field)) if field == "status"
                else rounded_hours(row.get(field)) if field in HOUR_FIELDS
                else row.get(field)
            )
            for field, label in fields.items()
        }
        for row in rows
    ]
