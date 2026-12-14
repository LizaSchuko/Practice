from pathlib import Path

import streamlit as st

from components.sidebar import render_sidebar


LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo.svg"


st.set_page_config(
    page_title="MergeFlow",
    page_icon=":material/hub:",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.logo(str(LOGO_PATH), size="large")


# Pages

overview = st.Page(
    "views/overview.py",
    title="Overview",
    icon=":material/dashboard:",
    default=True
)

new_analysis = st.Page(
    "views/new_analysis.py",
    title="New analysis",
    icon=":material/add_circle:"
)

projects = st.Page(
    "views/projects.py",
    title="My projects",
    icon=":material/folder:"
)

merge_requests = st.Page(
    "views/merge_requests.py",
    title="Merge requests",
    icon=":material/list_alt:"
)

dependencies = st.Page(
    "views/dependencies.py",
    title="Dependencies",
    icon=":material/account_tree:"
)

risks = st.Page(
    "views/risks.py",
    title="Risks & blockers",
    icon=":material/warning:"
)

authentication = st.Page(
    "views/authentication.py",
    title="Authentication"
)

profile = st.Page(
    "views/profile.py",
    title="My profile",
    icon=":material/account_circle:"
)

history = st.Page(
    "views/history.py",
    title="Analysis history",
    icon=":material/history:"
)


# Authentication

def open_authentication(mode):
    st.session_state["auth_requested_mode"] = mode
    st.switch_page(authentication)


def sign_out():
    st.session_state.clear()
    st.switch_page(overview)


# Header

def render_header(user):
    with st.container(
        horizontal=True,
        horizontal_alignment="right",
        vertical_alignment="center",
        gap="small"
    ):
        if user is None:
            if st.button("Sign in", icon=":material/login:"):
                open_authentication("Sign in")

            if st.button("Create account", type="primary"):
                open_authentication("Create account")

        else:
            if st.button(
                user["username"],
                icon=":material/account_circle:",
                type="secondary"
            ):
                st.switch_page(profile)

            if st.button(
                "Sign out",
                icon=":material/logout:",
                type="tertiary"
            ):
                sign_out()


# Navigation

user = st.session_state.get("current_user")

workspace_pages = [overview, new_analysis]
analytics_pages = [merge_requests, dependencies, risks]
account_pages = []

if user is not None:
    workspace_pages.append(projects)
    account_pages = [history, profile]


navigation = st.navigation(
    workspace_pages + analytics_pages + account_pages + [authentication],
    position="hidden"
)


if navigation.url_path != authentication.url_path:
    render_sidebar(
        workspace_pages,
        analytics_pages,
        account_pages,
        user
    )

    render_header(user)


navigation.run()