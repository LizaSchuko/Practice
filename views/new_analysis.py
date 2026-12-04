import streamlit as st

from components.layout import render_page_header


render_page_header(
    "New analysis",
    "Analyze your project's merge requests."
)

with st.container(border=True):
    st.subheader("Dataset")

    st.caption(
        "Upload a JSON dataset containing GitLab merge requests."
    )

    st.file_uploader(
        "Choose a JSON file",
        type=["json"]
    )

    st.button(
        "Run analysis",
        type="primary",
        disabled=True
    )

    st.caption("Dataset processing is not implemented yet.")