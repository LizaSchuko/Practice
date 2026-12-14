"""Positions and interactive rendering for MR dependencies."""

from math import ceil, sqrt

import networkx as nx
import plotly.graph_objects as go


def dependency_groups(edges):
    graph = nx.Graph()
    graph.add_edges_from((edge["source"], edge["target"]) for edge in edges)
    return sorted(nx.connected_components(graph), key=lambda nodes: (-len(nodes), min(nodes)))


def graph_positions(edges, focus, columns=None):
    graph = nx.DiGraph()
    graph.add_edges_from((edge["source"], edge["target"]) for edge in edges)

    if focus is not None:
        outgoing = sorted(graph.successors(focus))
        incoming = sorted(set(graph.predecessors(focus)) - set(outgoing))
        positions = {focus: (0, 0)}
        for x, nodes in ((-1, incoming), (1, outgoing)):
            for index, node in enumerate(nodes):
                positions[node] = (x, (len(nodes) - 1) / 2 - index)
        return positions
    components = dependency_groups(edges)
    columns = columns or ceil(sqrt(len(components)))
    positions = {}
    for index, nodes in enumerate(components):
        row, column = divmod(index, columns)
        condensed = nx.condensation(graph.subgraph(nodes))
        levels = [
            sorted(node for group in generation for node in condensed.nodes[group]["members"])
            for generation in nx.topological_generations(condensed)
        ]
        for level, members in enumerate(levels):
            x = level / (len(levels) - 1) if len(levels) > 1 else 0.5
            for offset, node in enumerate(members):
                y = offset / (len(members) - 1) if len(members) > 1 else 0.5
                positions[node] = (1.45 * column + x, -1.6 * row - y)
    return positions



def dependency_figure(edges, positions, focus, titles, dark, compact=False):
    fill = "#37305B" if dark else "#F1EDFE"
    ink = "#F3EFFF" if dark else "#30284F"
    line = "#AC9BEF" if dark else "#7866B8"
    figure = go.Figure()
    marker_size = 29 if compact else (34 if focus is None else 46)
    pairs = {(edge["source"], edge["target"]) for edge in edges}

    for source, target in sorted(pairs):
        x1, y1 = positions[source]
        x2, y2 = positions[target]
        shift = 6 if (target, source) in pairs else 0
        figure.add_annotation(
            x=x2, y=y2, ax=x1, ay=y1,
            xref="x", yref="y", axref="x", ayref="y",
            text="", showarrow=True, arrowhead=2, arrowwidth=1.5,
            arrowcolor=line, standoff=marker_size / 2, startstandoff=marker_size / 2,
            # Distinct tracks keep reciprocal links visible.
            xshift=-shift if y2 > y1 else shift if y2 < y1 else 0,
            yshift=shift if x2 > x1 else -shift if x2 < x1 else 0,
        )

    nodes = list(positions)
    for selected in (False, True):
        group = [node for node in nodes if (node == focus) == selected]
        if not group:
            continue
        figure.add_trace(go.Scatter(
            x=[positions[node][0] for node in group],
            y=[positions[node][1] for node in group],
            mode="markers+text",
            text=[str(node) for node in group],
            hovertext=[titles.get(node, "") for node in group],
            hovertemplate="MR %{text}<br>%{hovertext}<extra></extra>",
            textposition="middle center",
            textfont=dict(size=11, color="white" if selected else ink),
            marker=dict(
                size=marker_size, color="#6553BD" if selected else fill,
                line=dict(color=line, width=1.5),
            ),
            showlegend=False,
        ))

    x_values, y_values = zip(*positions.values())
    x_pad = max((max(x_values) - min(x_values)) * 0.18, 0.3)
    y_pad = max((max(y_values) - min(y_values)) * 0.18, 0.6)
    figure.update_layout(
        height=380 if compact else (520 if focus is None else 400),
        margin=dict(l=12, r=12, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=ink),
        dragmode="pan",
        xaxis=dict(visible=False, range=[min(x_values) - x_pad, max(x_values) + x_pad]),
        yaxis=dict(visible=False, range=[min(y_values) - y_pad, max(y_values) + y_pad]),
    )
    return figure
