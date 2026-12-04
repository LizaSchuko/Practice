
import streamlit as st

from components.sidebar import render_sidebar


st.set_page_config(
    page_title="MergeFlow",
    page_icon=":material/hub:",
    layout="wide",
    initial_sidebar_state="auto"
)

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

workspace_pages = [
    overview,
    new_analysis
]

analytics_pages = [
    merge_requests,
    dependencies,
    risks
]

navigation = st.navigation(
    workspace_pages + analytics_pages,
    position="hidden"
)

render_sidebar(
    workspace_pages,
    analytics_pages
)

navigation.run()
