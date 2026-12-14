
import plotly.graph_objects as go


def create_dependency_chart():
    nodes = {
        12: (0, 1),
        14: (0, -1),
        42: (1, 0),
        51: (2, 1),
        57: (2, -1),
        72: (3, 0)
    }

    edges = [
        (12, 42),
        (14, 42),
        (42, 51),
        (42, 57),
        (51, 72),
        (57, 72)
    ]

    edge_x = []
    edge_y = []

    for source, target in edges:
        x1, y1 = nodes[source]
        x2, y2 = nodes[target]

        edge_x.extend([x1, x2, None])
        edge_y.extend([y1, y2, None])

    edges_trace = go.Scatter(
        x=edge_x,
        y=edge_y,
        mode="lines",
        line=dict(
            width=1.5,
            color="#9290AA"
        ),
        hoverinfo="skip"
    )

    node_colors = [
        "#6758CA",
        "#6758CA",
        "#C65B69",
        "#6758CA",
        "#C89645",
        "#3C9C79"
    ]

    nodes_trace = go.Scatter(
        x=[position[0] for position in nodes.values()],
        y=[position[1] for position in nodes.values()],
        mode="markers+text",
        text=[f"!{node}" for node in nodes],
        textposition="middle center",
        textfont=dict(
            color="#FFFFFF",
            size=12
        ),
        marker=dict(
            size=42,
            color=node_colors
        ),
        hovertemplate="Merge request %{text}<extra></extra>"
    )

    figure = go.Figure(
        data=[edges_trace, nodes_trace]
    )

    figure.update_layout(
        showlegend=False,
        height=320,
        margin=dict(l=20, r=20, t=20, b=20),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False),
        yaxis=dict(visible=False)
    )

    return figure
