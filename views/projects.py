
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from components.layout import render_page_header

from modules.projects import (
    create_project,
    get_projects,
    update_project,
    delete_project
)


user = st.session_state.get("current_user")

if user is None:
    st.switch_page("views/authentication.py")


def render_create_project():
    with st.expander(
        ":material/add_circle: Create new project"
    ):
        with st.form(
            "create_project_form",
            clear_on_submit=True
        ):
            name = st.text_input(
                "Project name",
                max_chars=120,
                placeholder="Backend API"
            )

            description = st.text_area(
                "Description",
                placeholder="Describe your project",
                max_chars=1000
            )

            submitted = st.form_submit_button(
                "Create project",
                type="primary",
                width="stretch"
            )

        if submitted:
            try:
                create_project(
                    user["id"],
                    name,
                    description
                )

                st.session_state["project_notice"] = (
                    "Project created successfully."
                )

                st.rerun()

            except ValueError as error:
                st.error(str(error))

            except SQLAlchemyError:
                st.error("Unable to create project.")


def render_project_settings(project):
    project_id = project["id"]

    with st.expander("Project settings"):
        with st.form(f"edit_project_{project_id}"):
            name = st.text_input(
                "Project name",
                value=project["name"],
                max_chars=120
            )

            description = st.text_area(
                "Description",
                value=project["description"] or "",
                max_chars=1000
            )

            submitted = st.form_submit_button(
                "Save changes",
                width="stretch"
            )

        if submitted:
            try:
                update_project(
                    user["id"],
                    project_id,
                    name,
                    description
                )

                st.session_state["project_notice"] = (
                    "Project updated successfully."
                )

                st.rerun()

            except ValueError as error:
                st.error(str(error))

            except SQLAlchemyError:
                st.error("Unable to update project.")

        st.divider()
        st.markdown("**Delete project**")
        has_data = project["dataset_count"] > 0
        if has_data:
            st.warning(
                f"Deleting this project permanently removes all its datasets "
                f"({project['dataset_count']}) and saved analyses "
                f"({project['analysis_count']}). This cannot be undone."
            )
        else:
            st.caption("Deleting this project cannot be undone.")

        confirmed = st.checkbox(
            "I understand and want to permanently delete this project and its data",
            key=f"confirm_delete_{project_id}"
        )

        if st.button(
            "Delete project",
            key=f"delete_project_{project_id}",
            icon=":material/delete:",
            disabled=not confirmed
        ):
            try:
                deleted_analysis_ids = delete_project(
                    user["id"],
                    project_id,
                    delete_contents=has_data
                )

                # The destination for a new analysis can differ from the
                # project of an already saved analysis. Clear only what was deleted.
                if st.session_state.get("active_project_id") == project_id:
                    st.session_state.pop("active_project_id", None)
                if st.session_state.get("analysis_project_widget") == project_id:
                    st.session_state.pop("analysis_project_widget", None)
                if st.session_state.get("history_project_widget") == project_id:
                    st.session_state.pop("history_project_widget", None)
                if st.session_state.get("requested_history_project") == project_id:
                    st.session_state.pop("requested_history_project", None)

                current = st.session_state.get("current_analysis") or {}
                if current.get("saved_id") in deleted_analysis_ids:
                    st.session_state.pop("current_analysis", None)
                    st.session_state.pop("loaded_dataset", None)
                    st.session_state.pop("risks_pending_selection", None)

                st.session_state["project_notice"] = "Project deleted."
                st.rerun()

            except ValueError as error:
                st.error(str(error))
            except SQLAlchemyError:
                st.error("Unable to delete project. No changes were saved.")


def render_project_card(project):
    project_id = project["id"]

    with st.container(border=True):
        st.markdown(":material/folder: **PROJECT**")

        st.subheader(
            project["name"],
            anchor=False
        )

        st.caption(
            project["description"]
            or "No description"
        )

        metrics = st.grid(
            2,
            min_column_width=130
        )

        metrics.metric(
            "Analyses",
            project["analysis_count"]
        )

        metrics.metric(
            "Datasets",
            project["dataset_count"]
        )

        st.divider()

        if st.button(
            "New analysis",
            key=f"analyze_project_{project_id}",
            type="primary",
            width="stretch"
        ):
            st.session_state[
                "active_project_id"
            ] = project_id

            st.session_state.pop(
                "analysis_project_widget",
                None
            )

            st.switch_page("views/new_analysis.py")

        if st.button(
            "View history",
            key=f"project_history_{project_id}",
            icon=":material/history:",
            width="stretch"
        ):
            st.session_state[
                "requested_history_project"
            ] = project_id

            st.switch_page("views/history.py")

        render_project_settings(project)


render_page_header(
    "My projects",
    "Organize your analyses and engineering workspaces."
)


notice = st.session_state.pop(
    "project_notice",
    None
)

if notice:
    st.success(notice)


try:
    projects = get_projects(user["id"])

except SQLAlchemyError:
    st.error("Unable to load projects.")
    st.stop()


metrics = st.grid(
    2,
    min_column_width=200
)

metrics.metric(
    "Total projects",
    len(projects),
    border=True
)

metrics.metric(
    "Saved analyses",
    sum(
        project["analysis_count"]
        for project in projects
    ),
    border=True
)


render_create_project()


search = st.text_input(
    "Search projects",
    placeholder="Search by name or description",
    label_visibility="collapsed"
).strip().casefold()


filtered_projects = [
    project
    for project in projects
    if search in (
        project["name"]
        + " "
        + (project["description"] or "")
    ).casefold()
]


if not filtered_projects:
    with st.container(
        border=True,
        horizontal_alignment="center"
    ):
        st.subheader(
            "No projects found",
            anchor=False
        )

        st.caption(
            "Create a project to organize your analyses."
        )

else:
    grid = st.grid(
        3,
        min_column_width=300
    )

    for project in filtered_projects:
        with grid.cell():
            render_project_card(project)

