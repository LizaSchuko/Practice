import streamlit as st


def render_section(title, pages):
    with st.container(gap="small"):
        st.caption(title)

        for page in pages:
            st.page_link(page)


def render_sidebar(
    workspace_pages,
    analytics_pages,
    account_pages,
    user
):
    with st.sidebar:
        st.caption("Engineering intelligence")

        st.space("small")

        render_section("WORKSPACE", workspace_pages)

        st.space("medium")

        render_section("ANALYTICS", analytics_pages)

        st.space("medium")

        if user is not None:
            render_section("ACCOUNT", account_pages)

        else:
            st.caption("ACCOUNT")

            st.markdown(":material/person: **Guest**")

            st.caption(
                "Sign in to save your projects "
                "and access analysis history."
            )