from components.layout import render_page_header
from components.empty_state import render_empty_state


render_page_header(
    "Merge requests",
    "Explore and filter project merge requests."
)

render_empty_state(
    "No merge requests yet",
    "Run an analysis to explore merge requests.",
    ":material/list_alt:"
)