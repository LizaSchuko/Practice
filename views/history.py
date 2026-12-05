
from datetime import timezone

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from components.layout import render_page_header

from modules.history import (
    get_analysis_history,
    get_saved_analysis
)


user = st.session_state.get("current_user")

if user is None:
    st.switch_page("views/authentication.py")


render_page_header(
    title="Analysis history",
    description="Revisit and explore your previous analyses.",
    action_label="New analysis",
    action_page="views/new_analysis.py"
)


try:
    records = get_analysis_history(
        user["id"]
    )

except SQLAlchemyError:
    st.error("Unable to load analysis history.")
    st.stop()


if not records:
    with st.container(
        border=True,
        horizontal_alignment="center"
    ):
        st.subheader(
            ":material/history: No saved analyses yet",
            anchor=False,
            text_alignment="center"
        )

        st.caption(
            "Your completed analyses will appear here.",
            text_alignment="center"
        )

        if st.button(
            "Start new analysis",
            type="primary"
        ):
            st.switch_page(
                "views/new_analysis.py"
            )

    st.stop()


grid = st.grid(
    2,
    min_column_width=200
)

grid.metric(
    "Total analyses",
    len(records),
    border=True
)

latest = records[0]["created_at"].astimezone(
    timezone.utc
)

grid.metric(
    "Latest analysis",
    latest.strftime("%d.%m.%Y"),
    border=True
)


st.space("small")


search = st.text_input(
    "Search analyses",
    placeholder="Search by filename or project",
    label_visibility="collapsed"
).strip().casefold()


filtered_records = [
    record
    for record in records
    if search in (
        record["filename"]
        + " "
        + record["project_name"]
    ).casefold()
]


st.caption(
    f"Showing {len(filtered_records)} "
    f"of {len(records)} saved analyses"
)


for record in filtered_records:

    with st.container(border=True):

        with st.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center"
        ):
            with st.container(width="content"):

                st.subheader(
                    record["filename"],
                    anchor=False
                )

                st.caption(
                    record["project_name"]
                )

            if st.button(
                "Open analysis",
                key=f"open_analysis_{record['id']}",
                icon=":material/arrow_forward:"
            ):
                try:
                    saved = get_saved_analysis(
                        user["id"],
                        record["id"]
                    )

                    if saved is None:
                        st.error("Analysis not found.")

                    else:
                        st.session_state[
                            "loaded_dataset"
                        ] = {
                            "name": saved["filename"],
                            "data": saved["content"]
                        }

                        st.session_state[
                            "current_analysis"
                        ] = {
                            "result": saved["result"],
                            "saved_id": saved["id"]
                        }

                        st.switch_page(
                            "views/new_analysis.py"
                        )

                except SQLAlchemyError:
                    st.error(
                        "Unable to open analysis."
                    )

        st.divider()

        created_at = record[
            "created_at"
        ].astimezone(timezone.utc)

        st.caption(
            created_at.strftime(
                "%d.%m.%Y · %H:%M UTC"
            )
        )


if not filtered_records:
    st.info("No analyses match your search.")
