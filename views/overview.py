import streamlit as st

from components.empty_state import render_empty_state
from components.layout import render_metrics, render_page_header
from modules.display import status_label
from components.gitlab_notice import render_gitlab_notice, gitlab_metric


render_page_header(
    title="Project overview",
    description="Merge request activity and risks.",
    action_label="New analysis",
    action_page="views/new_analysis.py",
)

current = st.session_state.get("current_analysis")
loaded = st.session_state.get("loaded_dataset")

if current is None or loaded is None:
    render_empty_state(
        "Welcome to MergeFlow",
        "Load a dataset to explore merge requests and risks.",
        ":material/hub:",
    )
    st.stop()

result = current["result"]
st.text(loaded["name"])

if result.get("kind") != "team_analysis":
    st.info("This saved analysis contains a preliminary summary.")
    st.metric("Merge requests", result["merge_requests"])
    st.page_link("views/new_analysis.py", label="Run full analysis")
    st.stop()

parameters = result["parameters"]
st.caption(
    f"Snapshot {parameters['as_of']} · "
    f"Threshold {parameters['threshold_hours']} h"
)

render_gitlab_notice(loaded["data"], result)

dependencies = result["dependencies"]["dependencies"]
blocked_requests = {
    row["blocked_id"]
    for row in result["blocking"]["blockings"]
    if row["is_active"]
}
active_overlaps = sum(
    row["is_active"] for row in result["conflicts"]["conflicts"]
)

render_metrics([
    ("Merge requests", result["merge_requests"], ":material/merge:"),
    ("Dependencies", len(dependencies), ":material/account_tree:"),
    ("Blocked at snapshot", len(blocked_requests), ":material/lock:"),
    ("Active file overlaps", gitlab_metric(result, "overlap", active_overlaps), ":material/warning:"),
])

panels = st.grid(2, min_column_width=320)

with panels.cell(), st.container(border=True):
    st.subheader("Status in source data")
    status_rows = [
        {"Status": status_label(status), "Merge requests": count}
        for status, count in sorted(result["status_counts"].items())
    ]
    if status_rows:
        st.bar_chart(status_rows, x="Status", y="Merge requests", height=200)
    else:
        st.caption("The dataset contains no merge requests.")
    st.page_link("views/merge_requests.py", label="Explore merge requests")

with panels.cell(), st.container(border=True):
    st.subheader("Review queue")
    review = result["review"]["metrics"]
    st.metric("Waiting for review", gitlab_metric(result, "review", review["waiting_mrs"]))
    st.metric("Overdue reviews", gitlab_metric(result, "review", review["overdue_review_mrs"]))

st.subheader("Recommended actions")
recommendations = result["recommendations"]

if recommendations:
    st.dataframe(
        [
            {
                "Severity": item["severity"],
                "Action": item["title"],
                "MR IDs": ", ".join(str(mr_id) for mr_id in item["mr_ids"]),
                "Details": item["message"],
            }
            for item in recommendations
        ],
        hide_index=True,
        width="stretch",
    )
else:
    st.caption("No recommendations for this snapshot.")

