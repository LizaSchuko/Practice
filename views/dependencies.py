from collections import Counter
from html import escape

import streamlit as st

from modules.export import export_json
from components.dependency_graph import dependency_figure, dependency_groups, graph_positions
from components.empty_state import render_empty_state
from components.layout import render_metrics, render_page_header
from components.gitlab_notice import render_gitlab_notice
from modules.dependency_pdf import build_dependency_pdf


GRAPH_LIMIT = 60
GROUPS_PER_PAGE = 3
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
render_gitlab_notice(loaded["data"], result)
edges = result["dependencies"]["dependencies"]
if not edges:
    st.info("No dependencies detected in the available data." if isinstance(loaded["data"].get("gitlab_import"), dict)
            else "No dependencies found for this dataset.")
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
    user_agent = st.context.headers.get("User-Agent", "").lower()
    mobile = any(token in user_agent for token in ("mobile", "android", "iphone", "ipad"))
    compact = st.toggle("Compact graph", value=mobile)
    selection = st.selectbox(
        "Merge request",
        options=[ALL_REQUESTS, *mr_ids],
        index=1 if compact else 0,
        key=f"dependency_focus_{compact}",
        format_func=lambda node: (
            ALL_REQUESTS if node == ALL_REQUESTS else
            f"MR {node} · {titles[node]}" if titles.get(node) else f"MR {node}"
        ),
    )
    focus = None if selection == ALL_REQUESTS else selection
    visible = edges if focus is None else [
        edge for edge in edges if focus in (edge["source"], edge["target"])
    ]
    export_edges = visible[:GRAPH_LIMIT]
    graph_edges = export_edges
    if compact and focus is None:
        groups = dependency_groups(visible)
        page_count = (len(groups) + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE
        page = st.selectbox(
            "Graph page", range(page_count),
            format_func=lambda index: f"{index + 1} / {page_count}",
        )
        start = page * GROUPS_PER_PAGE
        nodes = set().union(*groups[start:start + GROUPS_PER_PAGE])
        graph_edges = [edge for edge in visible if edge["source"] in nodes][:GRAPH_LIMIT]

    positions = graph_positions(graph_edges, focus, columns=1 if compact else None)
    if compact:
        st.caption("Required MR → Dependent MR · Use + and − to zoom")
    else:
        st.caption("Required MR → Dependent MR · Drag to pan, scroll to zoom")
    st.plotly_chart(
        dependency_figure(
            graph_edges, positions, focus,
            {node: escape(titles.get(node, "")) for node in positions},
            dark=st.context.theme.type == "dark",
            compact=compact,
        ),
        config={
            "displaylogo": False,
            "displayModeBar": True if compact else "hover",
            "scrollZoom": not compact,
            "modeBarButtonsToRemove": ["toImage", "select2d", "lasso2d"] if compact else [],
        },
        width="stretch",
    )
    if len(graph_edges) < len(visible):
        st.caption(
            f"Map shows {len(graph_edges)} of {len(visible)} matching links. "
            "The table and PDF include all matching rows."
        )
    export_positions = graph_positions(export_edges, focus)
    st.download_button(
        "Download PDF",
        data=build_dependency_pdf(
            loaded["name"], snapshot, visible, export_edges, export_positions, focus,
        ),
        file_name="mergeflow-dependencies.pdf",
        mime="application/pdf",
        icon=":material/download:",
        on_click="ignore",
    )
    st.download_button(
        label="Download JSON",
        data=export_json(result["dependencies"]),
        file_name="mergeflow-dependencies.json",
        mime="application/json",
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

