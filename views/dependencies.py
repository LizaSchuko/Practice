from components.layout import render_page_header
from components.empty_state import render_empty_state


render_page_header(
    "Dependencies",
    "Explore relationships between merge requests."
)

render_empty_state(
    "No dependency graph yet",
    "Run an analysis to discover dependencies.",
    ":material/account_tree:"
)