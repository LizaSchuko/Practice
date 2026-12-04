
from collections import Counter

import streamlit as st

from components.layout import (
    render_page_header,
    render_metrics
)
from components.empty_state import render_empty_state


render_page_header(
    title="Project overview",
    description="Understand your team's merge risks.",
    action_label="New analysis",
    action_page="views/new_analysis.py"
)


loaded = st.session_state.get("loaded_dataset")

if loaded is None:
    render_empty_state(
        "Welcome to MergeFlow",
        "Load a dataset to explore your project's workflow.",
        ":material/hub:"
    )

    st.stop()


dataset = loaded["data"]
merge_requests = dataset["merge_requests"]

st.caption(f"Active dataset: {loaded['name']}")


metrics = [
    (
        "Merge requests",
        len(merge_requests),
        ":material/merge:"
    ),
    (
        "Dependencies",
        "—",
        ":material/account_tree:"
    ),
    (
        "Blocked requests",
        "—",
        ":material/lock:"
    ),
    (
        "Potential conflicts",
        "—",
        ":material/warning:"
    )
]

render_metrics(metrics)


panels = st.grid(
    2,
    min_column_width=400
)

with panels.cell():
    with st.container(border=True):
        st.subheader("Merge request status")

        state_counts = Counter(
            str(mr.get("state") or "unknown")
            for mr in merge_requests
        )

        for state, count in sorted(state_counts.items()):
            st.metric(
                state.capitalize(),
                count
            )

        st.page_link(
            "views/merge_requests.py",
            label="Explore merge requests",
            icon=":material/arrow_forward:"
        )


with panels.cell():
    with st.container(border=True):
        st.subheader("Analysis overview")

        st.info(
            "Dataset loaded. Analysis results "
            "will appear when the analysis modules "
            "are connected."
        )
