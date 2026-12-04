from pathlib import Path

import streamlit as st


LOGO_PATH = Path(__file__).resolve().parents[1] / "assets" / "logo.svg"


def render_sidebar(workspace_pages, analytics_pages):
    st.logo(
        str(LOGO_PATH),
        size="large"
    )

    with st.sidebar:
        st.subheader("MergeFlow")
        st.caption("Engineering intelligence")

        st.divider()

        st.caption("WORKSPACE")

        for page in workspace_pages:
            st.page_link(page)

        st.divider()

        st.caption("ANALYTICS")

        for page in analytics_pages:
            st.page_link(page)