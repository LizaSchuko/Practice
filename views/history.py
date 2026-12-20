
from datetime import timezone

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from components.layout import render_page_header

from modules.history import (
    get_analysis_history,
    get_saved_analysis
)
from modules.projects import get_projects
from modules.analysis_data import normalize_dataset
from modules.pipeline import GITLAB_ANALYSIS_VERSION, run_analysis as run_pipeline
from components.gitlab_notice import gitlab_metric


def restore_saved_analysis(saved):
    """Keep complete reports; reconstruct legacy summaries in memory."""
    result = saved["result"]

    is_gitlab = isinstance(saved["content"].get("gitlab_import"), dict)
    if result.get("kind") == "team_analysis" and (
        not is_gitlab or result.get("gitlab_analysis_version") == GITLAB_ANALYSIS_VERSION
    ):
        return {"result": result, "saved_id": saved["id"]}

    old_parameters = result.get("parameters") or {}
    as_of = old_parameters.get("as_of")
    if as_of is None:
        as_of = (saved["content"].get("gitlab_import") or {}).get("snapshot") if is_gitlab else None
        as_of = as_of or saved["created_at"].astimezone(timezone.utc).isoformat()

    threshold = old_parameters.get("threshold_hours")
    if threshold is None:
        threshold = 48

    dataset = normalize_dataset(saved["content"])
    result = run_pipeline(
        dataset,
        as_of=as_of,
        threshold_hours=threshold
    )

    return {
        "result": result,
        "saved_id": saved["id"],
        "history_recomputed": True,
    }


user = st.session_state.get("current_user")

if user is None:
    st.switch_page("views/authentication.py")


render_page_header(
    title="Analysis history",
    description="Revisit and explore your previous analyses.",
    action_label="New analysis",
    action_page="views/new_analysis.py"
)


try:
    records = get_analysis_history(user["id"])
    projects = get_projects(user["id"])

except SQLAlchemyError:
    st.error("Unable to load analysis history.")
    st.stop()


if not records:
    with st.container(
        border=True,
        horizontal_alignment="center"
    ):
        st.subheader(
            ":material/history: No saved analyses yet",
            anchor=False,
            text_alignment="center"
        )

        st.caption(
            "Your completed analyses will appear here.",
            text_alignment="center"
        )

        if st.button(
            "Start new analysis",
            type="primary"
        ):
            st.switch_page("views/new_analysis.py")

    st.stop()


grid = st.grid(
    2,
    min_column_width=200
)

grid.metric(
    "Total analyses",
    len(records),
    border=True
)

latest = records[0]["created_at"].astimezone(
    timezone.utc
)

grid.metric(
    "Latest analysis",
    latest.strftime("%d.%m.%Y"),
    border=True
)


project_names = {
    project["id"]: project["name"]
    for project in projects
}

project_options = [None] + list(project_names)


if "requested_history_project" in st.session_state:
    requested_project = st.session_state.pop(
        "requested_history_project"
    )

    st.session_state["history_project_widget"] = (
        requested_project
        if requested_project in project_options
        else None
    )


with st.container(border=True):
    filters = st.grid(
        2,
        min_column_width=230
    )

    search = filters.text_input(
        "Search analyses",
        placeholder="Search by filename, project or analysis ID"
    ).strip().casefold()

    selected_project = filters.selectbox(
        "Project",
        options=project_options,
        format_func=lambda value: (
            project_names[value]
            if value is not None
            else "All projects"
        ),
        key="history_project_widget"
    )


filtered_records = [
    record
    for record in records
    if (
        selected_project is None
        or record["project_id"] == selected_project
    )
    and search in (
        f"{record['filename']} {record['project_name']} "
        f"#{record['id']}"
    ).casefold()
]


st.caption(
    f"Showing {len(filtered_records)} "
    f"of {len(records)} saved analyses"
)


for record in filtered_records:
    with st.container(border=True):
        with st.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center"
        ):
            with st.container(width="content"):
                st.subheader(
                    record["filename"],
                    anchor=False
                )

                st.caption(
                    f"{record['project_name']} · Analysis #{record['id']}"
                )

            if st.button(
                "Open analysis",
                key=f"open_analysis_{record['id']}",
                icon=":material/arrow_forward:"
            ):
                try:
                    saved = get_saved_analysis(
                        user["id"],
                        record["id"]
                    )

                    if saved is None:
                        st.error("Analysis not found.")

                    else:
                        # Recalculate legacy summaries before modifying session state.
                        with st.spinner("Opening saved analysis…"):
                            current = restore_saved_analysis(saved)

                        st.session_state.pop("risks_pending_selection", None)
                        st.session_state[
                            "loaded_dataset"
                        ] = {
                            "name": saved["filename"],
                            "data": saved["content"]
                        }

                        st.session_state[
                            "current_analysis"
                        ] = current

                        st.session_state[
                            "active_project_id"
                        ] = saved["project_id"]

                        st.session_state.pop(
                            "analysis_project_widget",
                            None
                        )

                        st.switch_page(
                            "views/new_analysis.py"
                        )

                except SQLAlchemyError:
                    st.error("Unable to open analysis.")
                except (ValueError, KeyError, TypeError) as error:
                    st.error(f"Cannot restore the saved analysis: {error}")

        created_at = record["created_at"].astimezone(timezone.utc)
        st.caption(f"Saved: {created_at:%d.%m.%Y · %H:%M:%S} UTC")

        snapshot = record["snapshot"]
        threshold = record["threshold_hours"]
        snapshot_text = snapshot or "Not recorded"
        threshold_text = f"{threshold} h" if threshold is not None else "Not recorded"
        st.caption(f"Snapshot (UTC): {snapshot_text} · Threshold: {threshold_text}")

        if record["report_kind"] != "team_analysis":
            st.caption("Preliminary report · Open to reconstruct a full analysis.")

        needs_refresh = record.get("is_gitlab") and record.get("gitlab_analysis_version") != GITLAB_ANALYSIS_VERSION
        if needs_refresh:
            st.caption("Older GitLab report · Open to recalculate using corrected analysis rules.")
        metrics = st.grid(5, min_column_width=130)
        for label, field in (
            ("Merge requests", "merge_request_count"),
            ("Dependencies", "dependency_count"),
            ("Blocked MRs", "blocked_count"),
            ("Active overlaps", "overlap_count"),
            ("Overdue reviews", "overdue_count"),
        ):
            value = record[field]
            if needs_refresh and field != "merge_request_count":
                value = None
            elif field in ("overlap_count", "overdue_count"):
                value = gitlab_metric(record, "overlap" if field == "overlap_count" else "review", value)
            metrics.metric(label, value if value is not None else "—")


if not filtered_records:
    st.info("No analyses match your filters.")


