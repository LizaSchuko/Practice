from modules.display import format_hours, risk_table_rows, status_label


def test_readable_statuses():
    assert status_label("closed_unmerged") == "Blocker closed without merge"
    assert status_label("active") == "Active"
    assert status_label("opened") == "Open"
    assert status_label(None) == "Unknown"
    assert status_label("new_status") == "New status"


def test_four_decimal_hours():
    assert format_hours(342.218126) == "342.2181 h"
    assert format_hours(881.5) == "881.5000 h"
    assert format_hours(None) == "Unknown"


def test_risk_rows_preserve_data_and_precision():
    data = [{"status": "closed_unmerged", "duration_hours": 848.765567,
             "blocker_id": 5045, "threshold_exceeded": True}]
    fields = {"status": "Status", "duration_hours": "Duration (h)",
              "blocker_id": "Blocking MR", "threshold_exceeded": "Over threshold"}
    assert risk_table_rows(data, fields) == [{
        "Status": "Blocker closed without merge", "Duration (h)": 848.7656,
        "Blocking MR": 5045, "Over threshold": True,
    }]
    assert data[0]["duration_hours"] == 848.765567
    assert data[0]["status"] == "closed_unmerged"


def test_overlap_and_review_hours():
    assert risk_table_rows([{"overlap_hours": 12.1083333}],
                           {"overlap_hours": "Overlap (h)"}) == [{"Overlap (h)": 12.1083}]
    assert risk_table_rows([{"waiting_hours": None}],
                           {"waiting_hours": "Waiting (h)"}) == [{"Waiting (h)": None}]
