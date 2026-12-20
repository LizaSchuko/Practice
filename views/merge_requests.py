
import streamlit as st

from components.layout import render_page_header
from components.empty_state import render_empty_state
from modules.display import status_label


render_page_header(
    "Merge requests",
    "Explore and filter project merge requests."
)


loaded = st.session_state.get("loaded_dataset")

if loaded is None:
    render_empty_state(
        "No merge requests yet",
        "Load a dataset to explore merge requests.",
        ":material/list_alt:"
    )

    st.stop()


merge_requests = loaded["data"]["merge_requests"]

st.caption(f"Dataset: {loaded['name']}")


with st.container(border=True):
    st.subheader("Filters")

    filters = st.grid(
        3,
        min_column_width=200
    )

    search = filters.text_input(
        "Search",
        placeholder="Search by ID or title"
    )

    states = sorted({
        str(mr.get("state") or "unknown")
        for mr in merge_requests
    })

    selected_states = filters.multiselect(
        "Status",
        options=states,
        format_func=status_label
    )

    projects = sorted({
        str(mr.get("project_id"))
        for mr in merge_requests
        if mr.get("project_id") is not None
    })

    selected_projects = filters.multiselect(
        "Project",
        options=projects
    )


filtered_requests = []

for mr in merge_requests:
    state = str(mr.get("state") or "unknown")
    project = str(mr.get("project_id", ""))

    searchable_text = " ".join([
        str(mr.get("id", "")),
        str(mr.get("iid", "")),
        str(mr.get("title", ""))
    ]).casefold()

    if search.strip().casefold() not in searchable_text:
        continue

    if selected_states and state not in selected_states:
        continue

    if selected_projects and project not in selected_projects:
        continue

    filtered_requests.append(mr)


st.subheader("Results")

st.caption(
    f"Showing {len(filtered_requests)} "
    f"of {len(merge_requests)} merge requests"
)


rows = []

for mr in filtered_requests:
    rows.append({
        "ID": str(mr.get("id", "")),
        "MR": str(mr.get("iid", "")),
        "Title": str(mr.get("title") or "Untitled"),
        "Status": status_label(mr.get("state")),
        "Project": str(mr.get("project_id", ""))
    })


if rows:
    st.dataframe(
        rows,
        width="stretch",
        height=500,
        hide_index=True
    )

else:
    st.info("No merge requests match your filters.")

