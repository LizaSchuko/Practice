
from datetime import timezone

import streamlit as st

from components.layout import render_page_header


user = st.session_state.get("current_user")

if user is None:
    st.stop()


render_page_header(
    "My profile",
    "Manage your MergeFlow account."
)


with st.container(border=True):
    st.subheader(
        f":material/account_circle: {user['username']}"
    )

    st.caption("MergeFlow member")

    grid = st.grid(
        2,
        min_column_width=200
    )

    grid.metric(
        "Account ID",
        user["id"],
        border=True
    )

    grid.metric(
        "Account status",
        "Active",
        border=True
    )

    st.divider()

    st.text_input(
        "Username",
        value=user["username"],
        disabled=True
    )

    created_at = user["created_at"].astimezone(
        timezone.utc
    )

    st.text_input(
        "Member since (UTC)",
        value=created_at.strftime("%d.%m.%Y %H:%M"),
        disabled=True
    )


with st.container(border=True):
    st.subheader("Workspace activity")

    st.caption(
        "Access and manage your saved analyses."
    )

    st.page_link(
        "views/history.py",
        label="Analysis history",
        icon=":material/history:"
    )

    st.page_link(
        "views/new_analysis.py",
        label="Start new analysis",
        icon=":material/add_circle:"
    )
