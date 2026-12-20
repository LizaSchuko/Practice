import streamlit as st

from components.empty_state import render_empty_state
from components.layout import render_metrics, render_page_header
from modules.display import HOUR_FIELDS, format_hours, risk_table_rows, status_label
from components.gitlab_notice import render_gitlab_notice, gitlab_metric


TIME_BASIS_LABELS = {
    "note_timestamp": "Timestamp of a comment",
    "creation_time_estimate": "Estimated from MR creation time",
    "unknown": "Unknown",
}

EVIDENCE_SOURCE_LABELS = {
    "description": "MR description",
    "comment": "MR comment",
    "label": "MR label",
}

ACTOR_LABELS = {
    "human": "Human",
    "ai_agent": "AI agent",
    "unknown": "Unknown actor type",
}


def queue_risk_details(key):
    event = st.session_state.get(key, {})
    cells = event.get("selection", {}).get("cells", [])
    if cells:
        st.session_state["risks_pending_selection"] = (key, cells[0][0])
    else:
        selected = st.session_state.get("risks_pending_selection")
        if selected and selected[0] == key:
            st.session_state.pop("risks_pending_selection", None)


def dismiss_risk_details():
    selected = st.session_state.pop("risks_pending_selection", None)
    if selected:
        key = selected[0]
        if key in st.session_state:
            st.session_state[key] = {
                "selection": {"rows": [], "columns": [], "cells": []}
            }


def show_table(rows, fields, empty_message, key):
    if not rows:
        st.info(empty_message)
        return None

    st.caption("Click any cell in a row to see its details.")
    st.dataframe(
        risk_table_rows(rows, fields),
        column_config={
            label: st.column_config.NumberColumn(format="%.4f")
            for field, label in fields.items() if field in HOUR_FIELDS
        },
        hide_index=True,
        width="stretch",
        on_select=lambda: queue_risk_details(key),
        selection_mode="single-cell",
        key=key,
    )

    selected = st.session_state.get("risks_pending_selection")
    if selected and selected[0] == key:
        row_index = selected[1]
        if 0 <= row_index < len(rows):
            return rows[row_index]
    return None


def render_mr(mr_id, label, dataset_indexes):
    mrs, projects, users = dataset_indexes
    mr = mrs.get(mr_id)

    with st.container(border=True):
        st.caption(label)
        st.subheader(f"MR #{mr_id}")
        if mr is None:
            st.info("MR details are not available in the loaded dataset.")
            return

        st.text(mr.get("title") or "Untitled")
        project_id = mr.get("project_id")
        project = projects.get(project_id, {})
        project_name = project.get("path_with_namespace") or project.get("path")
        st.caption(
            f"{project_name or f'Project {project_id}'} · !{mr.get('iid', '—')}"
        )

        author = mr.get("author") or {}
        user = users.get(author.get("id", mr.get("author_id")), {})
        name = user.get("name") or author.get("name") or mr.get("author_name")
        actor = ACTOR_LABELS.get(
            user.get("actor_type", mr.get("actor_type")), "Unknown actor type"
        )
        st.text(f"{name or 'Unknown author'} · {actor}")
        st.caption(f"Created: {mr.get('created_at') or 'Unknown'}")


def render_blocking_details(row, dependencies, indexes, parameters):
    blocker_id = row["blocker_id"]
    blocked_id = row["blocked_id"]

    with st.container(border=True):
        st.caption(
            f"{status_label(row.get('status'))} · "
            f"{'Active at snapshot' if row.get('is_active') else 'Not active at snapshot'}"
        )

        left, right = st.columns(2)
        with left:
            render_mr(blocker_id, "Blocking MR · required first", indexes)
        with right:
            render_mr(blocked_id, "Blocked MR · depends on the first", indexes)

        duration = row.get("duration_hours")
        threshold = parameters["threshold_hours"]
        excess = None if duration is None else max(0, duration - threshold)
        cols = st.columns(3)
        cols[0].metric("Duration", format_hours(duration))
        cols[1].metric("Threshold", format_hours(threshold))
        cols[2].metric("Above threshold", format_hours(excess))

        st.caption(f"Started: {row.get('started_at') or 'Unknown'}")
        end = row.get("ended_at")
        if not end:
            end = "Ongoing at snapshot" if row.get("is_active") else "Unknown"
        st.caption(f"Ended: {end}")
        st.caption(
            "Time basis: "
            + TIME_BASIS_LABELS.get(row.get("time_basis"), "Unknown")
        )

        st.markdown("**Reason for blocking**")
        st.write(
            f"MR #{blocked_id} depends on MR #{blocker_id}. "
            "The dependency was detected by the analysis."
        )

        edge = dependencies.get((blocker_id, blocked_id))
        if edge:
            details = edge.get("evidence_details") or []
            if not details and edge.get("evidence"):
                details = [{"text": edge["evidence"], "detected_at": edge.get("detected_at")}]
            for detail in details:
                source = EVIDENCE_SOURCE_LABELS.get(
                    detail.get("source_kind"), "Dependency evidence"
                )
                date = detail.get("detected_at")
                st.caption(f"{source} · {date}" if date else source)
                st.text(detail.get("text") or "Evidence text unavailable.")
            if not details:
                st.info("No original evidence text is available.")
        else:
            st.info("The dependency evidence is not available in this report.")

        st.markdown("**Recommended action**")
        if row.get("status") == "closed_unmerged" and row.get("is_active"):
            st.write(
                "Check why the required MR was closed without merging. "
                "Find an alternative or resolve the dependency."
            )
        elif row.get("is_active"):
            st.write(
                "Coordinate with the author of the blocking MR and "
                "resolve the required changes before progressing the dependent MR."
            )
        elif row.get("status") == "unknown":
            st.write("Verify the missing or inconsistent dates and MR state.")
        else:
            st.write("This blocking link is no longer active at the selected snapshot.")


def render_conflict_details(row, indexes):
    with st.container(border=True):
        left, right = st.columns(2)
        with left:
            render_mr(row["mr_a_id"], "First MR", indexes)
        with right:
            render_mr(row["mr_b_id"], "Second MR", indexes)

        files = row.get("shared_files") or []
        left, right = st.columns(2)
        left.metric("Shared files", len(files))
        right.metric("Overlap duration", format_hours(row.get("overlap_hours")))
        st.caption(f"Started: {row.get('overlap_started_at') or 'Unknown'}")
        end = row.get("overlap_ended_at")
        st.caption(f"Ended: {end or ('Ongoing at snapshot' if row.get('is_active') else 'Unknown')}")
        st.markdown("**Shared files**")
        if files:
            for path in files:
                st.text(path)
        else:
            st.info("Shared file details are unavailable.")
        st.write(
            "Both MRs changed the same files during overlapping time periods. "
            "This is a potential conflict, not a confirmed Git merge conflict."
        )
        if row.get("is_active"):
            st.markdown("**Recommended action**")
            st.write("Coordinate the changes and review the shared files before merging.")


def render_review_details(row, indexes, parameters):
    with st.container(border=True):
        render_mr(row["mr_id"], "MR waiting for review", indexes)
        waiting = row.get("waiting_hours")
        threshold = parameters["threshold_hours"]
        excess = None if waiting is None else max(0, waiting - threshold)
        cols = st.columns(3)
        cols[0].metric("Waiting for review", format_hours(waiting))
        cols[1].metric("Threshold", format_hours(threshold))
        cols[2].metric("Above threshold", format_hours(excess))
        st.markdown("**Reason for delay**")
        st.write(
            "The MR has no recorded first review by the selected snapshot, "
            "and its waiting time exceeds the configured threshold. "
            "The dataset does not establish why a reviewer has not responded."
        )
        st.markdown("**Recommended action**")
        st.write("Assign or contact a reviewer and prioritize the pending review.")



def open_risk_details(kind, row, dependencies, indexes, parameters):
    titles = {
        "blocking": "Blocking details",
        "conflict": "File overlap details",
        "review": "Overdue review details",
    }

    @st.dialog(titles[kind], width="large", on_dismiss=dismiss_risk_details)
    def details():
        if kind == "blocking":
            render_blocking_details(row, dependencies, indexes, parameters)
        elif kind == "conflict":
            render_conflict_details(row, indexes)
        else:
            render_review_details(row, indexes, parameters)

    details()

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
if current.get("history_recomputed"):
    st.info("This older analysis was recalculated from its saved dataset. "
            "The original saved report was not changed.")

# Use the dataset belonging to the currently opened analysis, including history.
dataset = (st.session_state.get("loaded_dataset") or {}).get("data") or {}
render_gitlab_notice(dataset, report)
indexes = tuple(
    {item["id"]: item for item in dataset.get(collection, [])}
    for collection in ("merge_requests", "projects", "users")
)
dependencies = {
    (edge["source"], edge["target"]): edge
    for edge in report["dependencies"]["dependencies"]
}

blockings = report["blocking"]["blockings"]
conflicts = report["conflicts"]["conflicts"]
overdue = report["review"]["overdue_reviews"]
active_blocked = {row["blocked_id"] for row in blockings if row["is_active"]}
render_metrics([
    ("Blocked at snapshot", len(active_blocked), ":material/lock:"),
    ("Active file overlaps", gitlab_metric(report, "overlap", sum(row["is_active"] for row in conflicts)), ":material/warning:"),
    ("Overdue reviews", gitlab_metric(report, "review", len(overdue)), ":material/schedule:"),
])

blocking_tab, conflict_tab, review_tab = st.tabs(["Blockers", "File overlaps", "Overdue reviews"])
# Scope the selections to this particular in-memory analysis.
scope = id(current)
selection = None

with blocking_tab:
    active_only = st.toggle("Active blockers only", value=True)
    visible = [row for row in blockings if row["is_active"]] if active_only else blockings
    st.caption(f"{len(visible)} of {len(blockings)} blocking links")
    selected = show_table(visible, {
        "blocker_id": "Blocking MR",
        "blocked_id": "Blocked MR",
        "duration_hours": "Duration (h)",
        "threshold_exceeded": "Over threshold",
        "status": "Status",
    }, ("No blocking links found in available data; discussions are incomplete."
        if report.get("gitlab_coverage", {}).get("missing_discussions")
        else "No blocking links match this filter."), key=f"risks_blockers_{scope}_{active_only}")
    if selected is not None:
        selection = ("blocking", selected)

with conflict_tab:
    st.caption("Overlaps flag changes to shared files that may require coordination.")
    active_only = st.toggle("Active overlaps only", value=True)
    visible = [row for row in conflicts if row["is_active"]] if active_only else conflicts
    st.caption(f"{len(visible)} of {len(conflicts)} overlapping pairs")
    selected = show_table(visible, {
        "mr_a_id": "First MR",
        "mr_b_id": "Second MR",
        "shared_files": "Shared files",
        "overlap_hours": "Overlap (h)",
        "is_active": "Active",
    }, ("No overlaps found in available file and lifecycle data."
        if report.get("gitlab_coverage", {}).get("incomplete_files") or report.get("gitlab_coverage", {}).get("missing_completion")
        else "No file overlaps match this filter."), key=f"risks_overlaps_{scope}_{active_only}")
    if selected is not None:
        selection = ("conflict", selected)

with review_tab:
    selected = show_table(overdue, {
        "mr_id": "Merge request",
        "project_id": "Project",
        "waiting_hours": "Waiting (h)",
    }, ("No overdue reviews found in available data; some review information is missing."
        if report.get("gitlab_coverage", {}).get("missing_reviews")
        else "No merge requests are overdue for review."), key=f"risks_reviews_{scope}")
    if selected is not None:
        selection = ("review", selected)

if selection is not None:
    open_risk_details(*selection, dependencies, indexes, parameters)


