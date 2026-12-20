
from datetime import datetime, time, timedelta, timezone
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from components.layout import render_page_header

from modules.data_loader import parse_dataset_bytes
from modules.analysis_data import normalize_dataset
from modules.pipeline import run_analysis as run_pipeline
from modules.history import save_analysis
from modules.projects import get_projects
from modules.gitlab_client import GitLabError
from modules.gitlab_loader import import_gitlab_project
from components.gitlab_notice import render_gitlab_notice, gitlab_metric


def render_project_selector(user):
    if user is None:
        return None

    try:
        projects = get_projects(user["id"])

    except SQLAlchemyError:
        st.error("Unable to load projects.")
        return None

    project_names = {
        project["id"]: project["name"]
        for project in projects
    }

    options = [None] + list(project_names)

    active_project = st.session_state.get(
        "active_project_id"
    )

    if active_project not in options:
        active_project = None

    with st.container(border=True):
        st.subheader("Project workspace")

        project_id = st.selectbox(
            "Save next analysis to",
            options=options,
            index=options.index(active_project),
            format_func=lambda value: (
                project_names[value]
                if value is not None
                else "My workspace (default)"
            ),
            key="analysis_project_widget"
        )

        st.caption(
            "Changing the project does not move "
            "previously saved analyses."
        )

        st.page_link(
            "views/projects.py",
            label="Manage projects",
            icon=":material/folder:"
        )

    st.session_state[
        "active_project_id"
    ] = project_id

    return project_id


def save_current_analysis(
    user,
    loaded,
    current,
    project_id
):
    if current["saved_id"] is not None:
        return True

    try:
        analysis_id = save_analysis(
            user_id=user["id"],
            filename=loaded["name"],
            content=loaded["data"],
            result=current["result"],
            project_id=project_id
        )

        current["saved_id"] = analysis_id
        current.pop("save_error", None)

        return True

    except (SQLAlchemyError, ValueError) as error:
        original_error = getattr(
            error,
            "orig",
            None
        )

        current["save_error"] = (
            getattr(original_error, "sqlstate", None)
            or type(error).__name__
        )

        return False


def run_analysis(loaded, user, project_id):
    snapshot_date = st.session_state["analysis_snapshot_date"]
    snapshot_time = st.session_state["analysis_snapshot_time"]
    threshold_hours = st.session_state["analysis_threshold_hours"]
    metadata = loaded["data"].get("gitlab_import")
    as_of = metadata.get("snapshot") if isinstance(metadata, dict) else None
    if not as_of:
        as_of = datetime.combine(
            snapshot_date, snapshot_time, tzinfo=timezone.utc
        ).isoformat()

    try:
        with st.spinner("Analyzing merge requests…"):
            dataset = normalize_dataset(loaded["data"])
            result = run_pipeline(
                dataset,
                as_of=as_of,
                threshold_hours=threshold_hours,
            )
    except ValueError as error:
        st.error(f"Cannot analyze this dataset. {error}")
        return False

    current = {"result": result, "saved_id": None}
    st.session_state.pop("risks_pending_selection", None)
    st.session_state["loaded_dataset"] = loaded
    st.session_state["current_analysis"] = current

    if user is not None:
        save_current_analysis(user, loaded, current, project_id)

    return True


def load_and_analyze(filename, dataset, user, project_id):
    loaded = {"name": filename, "data": dataset}
    return run_analysis(loaded, user, project_id)

def render_gitlab_source(user, project_id):
    st.caption(
        "Import a single GitLab.com project. Public projects may be imported "
        "without a token with limited data; a read_api token enables more complete analysis and access to private projects. "
        "Large imports may take several minutes."
    )
    st.caption("The snapshot is taken when import completes. The review threshold above still applies.")
    if user is not None:
        st.info("The imported dataset, including MR descriptions and comments, "
                "will be saved in your MergeFlow project. Import only data you may store here.")

    today = datetime.now(timezone.utc).date()
    period = st.selectbox("Analysis period (UTC)", [
        "Last 30 days", "Last 90 days", "Last 365 days",
        "Custom period", "Entire project history",
    ], index=1, key="gitlab_period")
    st.caption("Includes MRs last updated during the selected period and all currently open MRs, "
               "even if they were updated earlier. Results describe the current snapshot, not a past snapshot.")
    start_date = end_date = None
    if period == "Custom period":
        left, right = st.columns(2)
        start_date = left.date_input("From (UTC)", value=today - timedelta(days=89),
                                     max_value=today, key="gitlab_start_date")
        end_date = right.date_input("Through (UTC)", value=today,
                                    max_value=today, key="gitlab_end_date")
    elif period != "Entire project history":
        days = {"Last 30 days": 30, "Last 90 days": 90, "Last 365 days": 365}[period]
        start_date, end_date = today - timedelta(days=days - 1), today

    # Clear all fields (including the token) on submission; never store the
    # token in history, cache, database, or analytical results.
    with st.form("gitlab_import_form", clear_on_submit=True):
        reference = st.text_input(
            "GitLab project URL or ID",
            placeholder="https://gitlab.com/group/project"
        )
        token = st.text_input(
            "Access token (optional)",
            type="password",
            help="Use a personal access token with read_api scope. Never use your GitLab password."
        )
        submitted = st.form_submit_button(
            "Import and analyze",
            type="primary",
            icon=":material/download:",
            width="stretch"
        )
    if not submitted:
        return

    if start_date is not None and start_date > end_date:
        st.error("Start date must not be after end date.")
        return
    period_start = datetime.combine(start_date, time.min, tzinfo=timezone.utc).isoformat() if start_date else None
    period_end = datetime.combine(end_date, time.max, tzinfo=timezone.utc).isoformat() if end_date else None

    progress_bar = st.progress(0, text="Connecting to GitLab…")

    def update_progress(done, total):
        progress_bar.progress(
            done / total if total else 1.0,
            text=f"Reading merge requests: {done}/{total}"
        )

    try:
        name, dataset = import_gitlab_project(reference, token, update_progress, period_start, period_end)
        progress_bar.progress(1.0, text="Running analysis…")
        if load_and_analyze(name, dataset, user, project_id):
            coverage = st.session_state["current_analysis"]["result"].get("gitlab_coverage", {})
            if coverage.get("missing_discussions") or coverage.get("missing_files"):
                st.success("GitLab project imported with limited data.")
            else:
                st.success("GitLab project imported successfully.")
    except GitLabError as error:
        st.error(str(error))
    except (ValueError, KeyError, TypeError):
        st.error("GitLab returned data that could not be analyzed. Your previous analysis is unchanged.")
    finally:
        progress_bar.empty()


def render_data_source(user, project_id):
    with st.container(border=True):
        st.subheader("Data source")
        source = st.radio(
            "Data source",
            ["Upload JSON", "Import from GitLab"],
            horizontal=True,
            label_visibility="collapsed",
            key="analysis_data_source",
        )
        if source == "Import from GitLab":
            render_gitlab_source(user, project_id)
            return

        uploaded_file = st.file_uploader(
            "Upload your dataset",
            type=["json"],
            max_upload_size=20
        )

        if st.button(
            "Analyze dataset",
            type="primary",
            icon=":material/play_arrow:",
            disabled=uploaded_file is None,
            width="stretch"
        ):
            try:
                dataset = parse_dataset_bytes(uploaded_file.getvalue())
                load_and_analyze(uploaded_file.name, dataset, user, project_id)
            except ValueError as error:
                st.error(f"Invalid dataset: {error}")


def render_dataset_overview(loaded):
    dataset = loaded["data"]
    merge_requests = dataset["merge_requests"]

    with st.container(border=True):
        st.subheader("Dataset overview")

        st.caption(
            f"Active dataset: {loaded['name']}"
        )

        grid = st.grid(
            3,
            min_column_width=180
        )

        grid.metric(
            "Merge requests",
            len(merge_requests),
            border=True
        )

        grid.metric(
            "Data sections",
            len(dataset),
            border=True
        )

        projects = dataset.get("projects")

        grid.metric(
            "GitLab projects",
            len(projects)
            if isinstance(projects, list)
            else "—",
            border=True
        )

        render_gitlab_notice(dataset, (st.session_state.get("current_analysis") or {}).get("result"))

        with st.expander("Dataset structure"):
            st.write(list(dataset.keys()))

        with st.expander("Preview JSON"):
            st.json(merge_requests[:3])

        st.page_link(
            "views/merge_requests.py",
            label="Explore merge requests",
            icon=":material/arrow_forward:"
        )


def render_analysis_results(
    current,
    loaded,
    user,
    project_id
):
    result = current["result"]

    with st.container(border=True):
        st.subheader("Analysis results")

        if result.get("kind") == "team_analysis":
            params = result["parameters"]
            st.caption(
                f"Snapshot {params['as_of']} · "
                f"Threshold {params['threshold_hours']} h"
            )

            active_blocked = {
                row["blocked_id"]
                for row in result["blocking"]["blockings"]
                if row["is_active"]
            }
            active_overlaps = sum(
                row["is_active"] for row in result["conflicts"]["conflicts"]
            )

            grid = st.grid(2, min_column_width=200)
            grid.metric(
                "Dependencies",
                len(result["dependencies"]["dependencies"]),
                border=True,
            )
            grid.metric("Blocked merge requests", len(active_blocked), border=True)
            grid.metric("Active file overlaps", gitlab_metric(result, "overlap", active_overlaps), border=True)
            grid.metric(
                "Overdue reviews",
                gitlab_metric(result, "review", result["review"]["metrics"]["overdue_review_mrs"]),
                border=True,
            )
        else:
            st.caption("This saved report contains a preliminary summary.")
            st.write(result.get("status_counts", {}))
            if st.button("Run full analysis", key="upgrade_saved_analysis"):
                if run_analysis(loaded, user, project_id):
                    st.rerun()
        st.divider()

        if current.get("history_recomputed"):
            st.info(
                "This older report has been recalculated from its saved dataset. "
                "Its original saved record was not changed. "
                "If the original settings were missing, the saved date and "
                "a 48-hour threshold were used."
            )
            if st.button("Run and save a new analysis", key="recompute_legacy_analysis"):
                if run_analysis(loaded, user, project_id):
                    st.rerun()

        if current["saved_id"] is not None:
            st.success(
                "Original analysis is saved."
                if current.get("history_recomputed")
                else "Analysis saved successfully."
            )

            st.caption(
                f"Analysis ID: {current['saved_id']}"
            )

            if user is not None:
                st.page_link(
                    "views/history.py",
                    label="Open analysis history",
                    icon=":material/history:"
                )

        elif user is None:
            st.info(
                "Sign in to save your analysis "
                "and access it later."
            )

            with st.container(
                horizontal=True,
                gap="small"
            ):
                if st.button(
                    "Sign in",
                    key="analysis_sign_in"
                ):
                    st.session_state[
                        "auth_requested_mode"
                    ] = "Sign in"

                    st.switch_page(
                        "views/authentication.py"
                    )

                if st.button(
                    "Create account",
                    key="analysis_register",
                    type="primary"
                ):
                    st.session_state[
                        "auth_requested_mode"
                    ] = "Create account"

                    st.switch_page(
                        "views/authentication.py"
                    )

        else:
            if current.get("save_error"):
                st.error(
                    "Unable to save analysis. "
                    "Your results are still available."
                )

                st.caption(
                    f"Error code: {current['save_error']}"
                )

            else:
                st.info(
                    "This analysis has not been saved yet."
                )

            if st.button(
                "Save to selected project",
                type="primary",
                icon=":material/bookmark:"
            ):
                save_current_analysis(
                    user,
                    loaded,
                    current,
                    project_id
                )

                st.rerun()


render_page_header(
    "New analysis",
    "Upload and analyze your project's merge requests."
)


user = st.session_state.get("current_user")


if user is None:
    st.caption(
        "No account required. "
        "Sign in to save your analysis history."
    )


project_id = render_project_selector(user)
with st.expander("Analysis settings"):
    st.caption("Date and time apply to JSON datasets; GitLab imports use the current snapshot.")
    st.date_input(
        "Snapshot date (UTC)",
        value=datetime(2026, 5, 1).date(),
        key="analysis_snapshot_date",
    )
    st.time_input(
        "Snapshot time (UTC)",
        value=time(0, 0),
        key="analysis_snapshot_time",
    )
    st.number_input(
        "Threshold (hours)",
        min_value=1,
        value=48,
        step=1,
        key="analysis_threshold_hours",
    )
render_data_source(user, project_id)


loaded = st.session_state.get("loaded_dataset")


if loaded is not None:
    render_dataset_overview(loaded)

    current = st.session_state.get(
        "current_analysis"
    )

    if current is None:
        if st.button(
            "Run full analysis",
            type="primary",
            icon=":material/play_arrow:"
        ):
            if run_analysis(loaded, user, project_id):
                st.rerun()

    else:
        render_analysis_results(
            current,
            loaded,
            user,
            project_id
        )

    if st.button(
        "Clear workspace",
        icon=":material/delete:",
        type="tertiary"
    ):
        st.session_state.pop(
            "loaded_dataset",
            None
        )

        st.session_state.pop(
            "current_analysis",
            None
        )

        st.rerun()

