
import streamlit as st

from components.layout import (
    render_page_header,
    render_metrics
)
from components.charts import create_dependency_chart


render_page_header(
    title="Project overview",
    description="Understand your team's merge risks.",
    action_label="New analysis",
    action_page="views/new_analysis.py"
)

st.caption("Demo workspace · Sample data")

metrics = [
    ("Merge requests", 128, ":material/merge:"),
    ("Dependencies", 46, ":material/account_tree:"),
    ("Blocked requests", 12, ":material/lock:"),
    ("Potential conflicts", 8, ":material/warning:")
]

render_metrics(metrics)

st.subheader("Analysis overview")

panels = st.grid(
    2,
    min_column_width=420,
    gap="small"
)

with panels.cell():
    with st.container(border=True):
        st.subheader("Requires attention")

        issues = [
            (
                "!42 · Authentication service",
                "Blocks 3 merge requests",
                "orange",
                "Blocked"
            ),
            (
                "!57 · Database schema",
                "2 potential conflicts",
                "red",
                "Conflict risk"
            ),
            (
                "!68 · Refactor API routes",
                "Dependency cycle detected",
                "red",
                "Dependency cycle"
            )
        ]

        for title, description, color, status in issues:
            st.markdown(f"**{title}**")
            st.caption(description)
            st.markdown(f":{color}[{status}]")
            st.divider()

        st.page_link(
            "views/risks.py",
            label="View all risks",
            icon=":material/arrow_forward:"
        )

with panels.cell():
    with st.container(border=True):
        st.subheader("Dependency overview")

        st.plotly_chart(
            create_dependency_chart(),
            width="stretch",
            config={"displaylogo": False}
        )

        st.page_link(
            "views/dependencies.py",
            label="Explore dependencies",
            icon=":material/arrow_forward:"
        )
