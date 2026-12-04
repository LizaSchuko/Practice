import streamlit as st


def render_empty_state(title, description, icon):
    with st.container(
        border=True,
        horizontal_alignment="center"
    ):
        st.markdown(f"### {icon} {title}")
        st.caption(description)

        if st.button(
            "Start new analysis",
            type="primary"
        ):
            st.switch_page("views/new_analysis.py")