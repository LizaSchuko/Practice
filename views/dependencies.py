from collections import Counter
from html import escape

import streamlit as st

from components.dependency_graph import dependency_figure, graph_positions
from components.empty_state import render_empty_state
from components.layout import render_metrics, render_page_header
from modules.dependency_pdf import build_dependency_pdf


GRAPH_LIMIT = 60
ALL_REQUESTS = "All merge requests"

render_page_header(
    title="Dependencies",
    description="Trace which merge requests must land first.",
)

current = st.session_state.get("current_analysis")
loaded = st.session_state.get("loaded_dataset")
if not current or not loaded or current["result"].get("kind") != "team_analysis":
    render_empty_state(
        "No dependency report yet",
        "Run a full analysis to see dependencies between merge requests.",
        ":material/account_tree:",
    )
    st.stop()

result = current["result"]
edges = result["dependencies"]["dependencies"]
if not edges:
    st.info("No dependencies found for this dataset.")
    st.stop()

titles = {
    mr.get("id"): str(mr.get("title") or "")
    for mr in loaded["data"]["merge_requests"]
}
degree = Counter(edge[key] for edge in edges for key in ("source", "target"))
mr_ids = sorted(degree, key=lambda node: (-degree[node], node))
snapshot = result["parameters"]["as_of"]
st.caption(f"Snapshot · {snapshot}")
render_metrics([
    ("Dependencies", len(edges), ":material/account_tree:"),
    ("Linked merge requests", len(mr_ids), ":material/merge:"),
    ("Cycles", len(result["graph"]["cycles"]), ":material/sync:"),
])

with st.container(border=True):
    st.subheader("Dependency map")
    selection = st.selectbox(
        "Merge request",
        options=[ALL_REQUESTS, *mr_ids],
        index=0,
        format_func=lambda node: (
            ALL_REQUESTS if node == ALL_REQUESTS else
            f"MR {node} · {titles[node]}" if titles.get(node) else f"MR {node}"
        ),
    )
    focus = None if selection == ALL_REQUESTS else selection
    visible = edges if focus is None else [
        edge for edge in edges if focus in (edge["source"], edge["target"])
    ]
    graph_edges = visible[:GRAPH_LIMIT]
    positions = graph_positions(graph_edges, focus)
    st.caption("Required MR → Dependent MR · Drag to pan, scroll to zoom")
    st.plotly_chart(
        dependency_figure(
            graph_edges, positions, focus,
            {node: escape(titles.get(node, "")) for node in positions},
            dark=st.context.theme.type == "dark",
        ),
        config={"displaylogo": False, "scrollZoom": True},
        width="stretch",
    )
    if len(visible) > GRAPH_LIMIT:
        st.caption(f"The map shows {GRAPH_LIMIT} of {len(visible)} links. The table and PDF include all matching rows.")
    st.download_button(
        "Download PDF",
        data=build_dependency_pdf(
            loaded["name"], snapshot, visible, graph_edges, positions, focus,
        ),
        file_name="mergeflow-dependencies.pdf",
        mime="application/pdf",
        icon=":material/download:",
        on_click="ignore",
    )

with st.container(border=True):
    st.subheader("Dependency links")
    st.caption(f"{len(visible)} of {len(edges)} links")
    rows = [
        {
            "Required MR": f"#{edge['source']}",
            "Dependent MR": f"#{edge['target']}",
            "Type": str(edge.get("type") or "Unknown").replace("_", " ").capitalize(),
            "Evidence": edge.get("evidence") or "—",
        }
        for edge in visible
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        height=min(350, 38 + 35 * len(rows)),
        column_config={
            "Required MR": st.column_config.TextColumn(width="small"),
            "Dependent MR": st.column_config.TextColumn(width="small"),
            "Type": st.column_config.TextColumn(width="small"),
            "Evidence": st.column_config.TextColumn(width="large"),
        },
    )
