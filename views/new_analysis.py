
from pathlib import Path

import streamlit as st

from components.layout import render_page_header
from modules.data_loader import (
    parse_dataset_bytes,
    read_dataset_file
)


SAMPLE_DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "dataset.json"
)


render_page_header(
    "New analysis",
    "Upload a dataset to explore your project's merge risks."
)


with st.container(border=True):
    st.subheader("Data source")

    source = st.radio(
        "Choose a data source",
        ["Upload JSON", "Use sample dataset"],
        horizontal=True
    )

    if source == "Upload JSON":
        uploaded_file = st.file_uploader(
            "Upload your dataset",
            type=["json"],
            max_upload_size=20
        )

        if st.button(
            "Load dataset",
            type="primary",
            disabled=uploaded_file is None
        ):
            try:
                dataset = parse_dataset_bytes(
                    uploaded_file.getvalue()
                )

                st.session_state["loaded_dataset"] = {
                    "name": uploaded_file.name,
                    "data": dataset
                }

            except ValueError as error:
                st.error(f"Invalid dataset: {error}")

    else:
        st.caption(
            "Use the bundled GitLab dataset "
            "to explore the application."
        )

        if st.button(
            "Load sample dataset",
            type="primary"
        ):
            try:
                dataset = read_dataset_file(
                    SAMPLE_DATASET_PATH
                )

                st.session_state["loaded_dataset"] = {
                    "name": SAMPLE_DATASET_PATH.name,
                    "data": dataset
                }

            except (OSError, ValueError) as error:
                st.error(f"Unable to load dataset: {error}")


loaded = st.session_state.get("loaded_dataset")

if loaded is not None:
    dataset = loaded["data"]
    merge_requests = dataset["merge_requests"]

    st.success("Active dataset: " + loaded["name"])

    with st.container(border=True):
        st.subheader("Dataset overview")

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

        grid.metric(
            "Projects",
            len(dataset["projects"])
            if isinstance(dataset.get("projects"), list)
            else "—",
            border=True
        )

        with st.expander("Dataset structure"):
            st.write(list(dataset.keys()))

        with st.expander("Preview JSON"):
            st.json(merge_requests[:3])

    st.page_link(
        "views/merge_requests.py",
        label="Explore merge requests",
        icon=":material/arrow_forward:"
    )

    st.button(
        "Run analysis",
        type="primary",
        disabled=True,
        help="Analysis modules are not connected yet."
    )

    if st.button("Clear dataset"):
        del st.session_state["loaded_dataset"]
        st.rerun()
