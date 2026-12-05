
from pathlib import Path

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from components.layout import render_page_header

from modules.data_loader import (
    parse_dataset_bytes,
    read_dataset_file
)
from modules.dataset_summary import analyze_dataset
from modules.history import save_analysis


SAMPLE_DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "dataset.json"
)


def save_current_analysis(user, loaded, current):

    if current["saved_id"] is not None:
        return True

    try:
        analysis_id = save_analysis(
            user_id=user["id"],
            filename=loaded["name"],
            content=loaded["data"],
            result=current["result"]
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

        error_code = getattr(
            original_error,
            "sqlstate",
            None
        )

        current["save_error"] = (
            error_code
            or type(error).__name__
        )

        return False


def run_analysis(loaded, user):

    result = analyze_dataset(
        loaded["data"]
    )

    current = {
        "result": result,
        "saved_id": None
    }

    st.session_state["current_analysis"] = current

    if user is not None:
        save_current_analysis(
            user,
            loaded,
            current
        )


def load_and_analyze(filename, dataset, user):

    loaded = {
        "name": filename,
        "data": dataset
    }

    st.session_state["loaded_dataset"] = loaded

    run_analysis(
        loaded,
        user
    )


def render_data_source(user):

    with st.container(border=True):

        st.subheader("Data source")

        source = st.segmented_control(
            "Choose a data source",
            [
                "Upload JSON",
                "Use sample dataset"
            ],
            default="Upload JSON",
            label_visibility="collapsed",
            width="stretch"
        )

        if source == "Upload JSON":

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
                    dataset = parse_dataset_bytes(
                        uploaded_file.getvalue()
                    )

                    load_and_analyze(
                        uploaded_file.name,
                        dataset,
                        user
                    )

                except ValueError as error:
                    st.error(
                        f"Invalid dataset: {error}"
                    )

        elif source == "Use sample dataset":

            st.caption(
                "Explore MergeFlow using the "
                "bundled GitLab dataset."
            )

            if st.button(
                "Analyze sample dataset",
                type="primary",
                icon=":material/play_arrow:",
                width="stretch"
            ):

                try:
                    dataset = read_dataset_file(
                        SAMPLE_DATASET_PATH
                    )

                    load_and_analyze(
                        SAMPLE_DATASET_PATH.name,
                        dataset,
                        user
                    )

                except (OSError, ValueError) as error:
                    st.error(
                        f"Unable to load dataset: {error}"
                    )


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
            "Projects",
            len(projects)
            if isinstance(projects, list)
            else "—",
            border=True
        )

        with st.expander("Dataset structure"):
            st.write(
                list(dataset.keys())
            )

        with st.expander("Preview JSON"):
            st.json(
                merge_requests[:3]
            )

        st.page_link(
            "views/merge_requests.py",
            label="Explore merge requests",
            icon=":material/arrow_forward:"
        )


def render_analysis_results(
    current,
    loaded,
    user
):

    result = current["result"]

    with st.container(border=True):

        st.subheader("Analysis results")

        st.caption("Preliminary dataset analysis")

        grid = st.grid(
            2,
            min_column_width=200
        )

        grid.metric(
            "Merge requests",
            result["merge_requests"],
            border=True
        )

        grid.metric(
            "Data sections",
            result["data_sections"],
            border=True
        )

        status_counts = result["status_counts"]

        if status_counts:

            st.subheader(
                "Merge request status"
            )

            chart_data = [
                {
                    "Status": status,
                    "Merge requests": count
                }
                for status, count
                in status_counts.items()
            ]

            st.bar_chart(
                chart_data,
                x="Status",
                y="Merge requests"
            )

        st.caption(
            "Full dependency and conflict analysis "
            "is not connected yet."
        )

        st.divider()

        if current["saved_id"] is not None:

            st.success(
                "Analysis saved successfully."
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
                "Your analysis is available in this "
                "session. Sign in to save it permanently."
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
                    "This analysis has not "
                    "been saved yet."
                )

            if st.button(
                "Save to history",
                type="primary",
                icon=":material/bookmark:"
            ):

                save_current_analysis(
                    user,
                    loaded,
                    current
                )

                st.rerun()


render_page_header(
    "New analysis",
    "Upload and analyze your project's "
    "merge requests."
)


user = st.session_state.get("current_user")


if user is None:
    st.caption(
        "No account required. "
        "Sign in to save your analysis history."
    )


render_data_source(user)


loaded = st.session_state.get(
    "loaded_dataset"
)


if loaded is not None:

    render_dataset_overview(loaded)

    current = st.session_state.get(
        "current_analysis"
    )

    if current is None:

        if st.button(
            "Run preliminary analysis",
            type="primary",
            icon=":material/play_arrow:"
        ):

            run_analysis(
                loaded,
                user
            )

            st.rerun()

    else:

        render_analysis_results(
            current,
            loaded,
            user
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
