import streamlit as st

from components.empty_state import render_empty_state
from components.layout import render_metrics, render_page_header


def show_table(rows, fields, empty_message):
    if not rows:
        st.info(empty_message)
        return
    st.dataframe(
        [{label: row.get(key) for key, label in fields.items()} for row in rows],
        hide_index=True,
        width="stretch",
    )


render_page_header(
    "Risks & blockers",
    "See blocked merge requests, overlapping file changes and overdue reviews.",
)

current = st.session_state.get("current_analysis")
if not current or current["result"].get("kind") != "team_analysis":
    render_empty_state(
        "No full analysis yet",
        "Run an analysis to see risks for your dataset.",
        ":material/shield:",
    )
    st.stop()

report = current["result"]
parameters = report["parameters"]
st.caption(f"Snapshot {parameters['as_of']} · Threshold {parameters['threshold_hours']} h")

blockings = report["blocking"]["blockings"]
conflicts = report["conflicts"]["conflicts"]
overdue = report["review"]["overdue_reviews"]
active_blocked = {row["blocked_id"] for row in blockings if row["is_active"]}
render_metrics([
    ("Blocked at snapshot", len(active_blocked), ":material/lock:"),
    ("Active file overlaps", sum(row["is_active"] for row in conflicts), ":material/warning:"),
    ("Overdue reviews", len(overdue), ":material/schedule:"),
])

blocking_tab, conflict_tab, review_tab = st.tabs(["Blockers", "File overlaps", "Overdue reviews"])

with blocking_tab:
    active_only = st.toggle("Active blockers only", value=True)
    visible = [row for row in blockings if row["is_active"]] if active_only else blockings
    st.caption(f"{len(visible)} of {len(blockings)} blocking links")
    show_table(visible, {
        "blocker_id": "Blocking MR",
        "blocked_id": "Blocked MR",
        "duration_hours": "Duration (h)",
        "threshold_exceeded": "Over threshold",
        "status": "Status",
    }, "No blocking links match this filter.")

with conflict_tab:
    st.caption("Overlaps flag changes to shared files that may require coordination.")
    active_only = st.toggle("Active overlaps only", value=True)
    visible = [row for row in conflicts if row["is_active"]] if active_only else conflicts
    st.caption(f"{len(visible)} of {len(conflicts)} overlapping pairs")
    show_table(visible, {
        "mr_a_id": "First MR",
        "mr_b_id": "Second MR",
        "shared_files": "Shared files",
        "overlap_hours": "Overlap (h)",
        "is_active": "Active",
    }, "No file overlaps match this filter.")

with review_tab:
    show_table(overdue, {
        "mr_id": "Merge request",
        "project_id": "Project",
        "waiting_hours": "Waiting (h)",
    }, "No merge requests are overdue for review.")
