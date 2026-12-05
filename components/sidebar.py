
import streamlit as st


def render_sidebar(
    workspace_pages,
    analytics_pages,
    account_pages,
    user
):
    with st.sidebar:

        st.page_link(
            workspace_pages[0],
            label="**MergeFlow**",
            help="Return to the overview"
        )

        st.caption("Engineering intelligence")

        with st.container(gap="small"):
            st.caption("WORKSPACE")

            for page in workspace_pages:
                st.page_link(page)

        st.space("medium")

        with st.container(gap="small"):
            st.caption("ANALYTICS")

            for page in analytics_pages:
                st.page_link(page)

        st.space("medium")

        with st.container(gap="small"):
            st.caption("ACCOUNT")

            if user is None:
                st.markdown(
                    ":material/person: **Guest**"
                )

                st.caption(
                    "Create an account to save "
                    "your analysis history."
                )

            else:
                st.markdown(
                    f":material/account_circle: "
                    f"**{user['username']}**"
                )

                for page in account_pages:
                    st.page_link(page)
