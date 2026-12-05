
from pathlib import Path

import streamlit as st

from components.sidebar import render_sidebar


LOGO_PATH = (
    Path(__file__).resolve().parent
    / "assets"
    / "logo.svg"
)


st.set_page_config(
    page_title="MergeFlow",
    page_icon=":material/hub:",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.logo(str(LOGO_PATH), size="large")


def open_authentication(page, mode):
    st.session_state["auth_requested_mode"] = mode
    st.switch_page(page)


def sign_out(overview):
    st.session_state.clear()
    st.switch_page(overview)


user = st.session_state.get("current_user")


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


workspace_pages = [
    overview,
    new_analysis
]

if user is not None:
    workspace_pages.append(projects)


analytics_pages = [
    merge_requests,
    dependencies,
    risks
]

account_pages = (
    [profile, history]
    if user is not None
    else []
)


available_pages = (
    workspace_pages
    + analytics_pages
    + account_pages
    + [authentication]
)


navigation = st.navigation(
    available_pages,
    position="hidden"
)


if navigation.url_path != authentication.url_path:
    render_sidebar(
        workspace_pages,
        analytics_pages,
        account_pages,
        user
    )

    with st.container(
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center"
    ):
        st.page_link(
            overview,
            label="**MergeFlow**",
            icon=":material/home:",
            help="Return to the overview"
        )

        with st.container(
            horizontal=True,
            horizontal_alignment="right",
            width="content",
            gap="small"
        ):
            if user is None:
                if st.button(
                    "Sign in",
                    key="header_sign_in",
                    icon=":material/login:"
                ):
                    open_authentication(
                        authentication,
                        "Sign in"
                    )

                if st.button(
                    "Create account",
                    key="header_register",
                    type="primary"
                ):
                    open_authentication(
                        authentication,
                        "Create account"
                    )

            else:
                if st.button(
                    "History",
                    key="header_history",
                    icon=":material/history:"
                ):
                    st.switch_page(history)

                if st.button(
                    user["username"],
                    key="header_profile",
                    icon=":material/account_circle:",
                    type="primary",
                    help="Open your profile"
                ):
                    st.switch_page(profile)

                if st.button(
                    "Sign out",
                    key="header_sign_out",
                    icon=":material/logout:",
                    type="tertiary"
                ):
                    sign_out(overview)


navigation.run()
