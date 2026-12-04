import streamlit as st


def render_page_header(
    title,
    description,
    action_label=None,
    action_page=None
):
    with st.container(
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center"
    ):
        with st.container():
            st.title(title)
            st.caption(description)

        if action_label and action_page:
            if st.button(
                action_label,
                type="primary"
            ):
                st.switch_page(action_page)


def render_metrics(metrics):
    grid = st.grid(
        4,
        min_column_width=220,
        gap="small"
    )

    for label, value, icon in metrics:
        grid.metric(
            label=label,
            value=value,
            icon=icon,
            border=True
        )