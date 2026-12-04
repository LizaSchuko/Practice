import streamlit as st

st.set_page_config(
    page_title="MergeFlow",
    layout="wide",
    initial_sidebar_state="auto"
)

st.sidebar.title("MergeFlow")
st.sidebar.caption("Engineering intelligence")

st.title("Project overview")
st.caption("Monitor your team's merge risks.")

st.button("New analysis", type="primary")

st.divider()

st.subheader("Project statistics")

st.metric("Merge requests", "128")
st.metric("Dependencies", "46")
st.metric("Blocked requests", "12")
st.metric("Potential conflicts", "8")