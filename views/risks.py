from components.layout import render_page_header
from components.empty_state import render_empty_state


render_page_header(
    "Risks & blockers",
    "Identify potential conflicts and development blockers."
)

render_empty_state(
    "No analysis results yet",
    "Run an analysis to identify project risks.",
    ":material/shield:"
)