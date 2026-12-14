
from sqlalchemy import select, func

from modules.database import get_session
from modules.models import (
    User,
    Project,
    Dataset,
    Analysis
)


def validate_project_name(name):
    name = name.strip()

    if not 1 <= len(name) <= 120:
        raise ValueError(
            "Project name must contain 1–120 characters."
        )

    return name


def create_project(user_id, name, description=""):
    name = validate_project_name(name)
    description = description.strip()

    with get_session() as session:
        user = session.get(
            User,
            user_id,
            with_for_update=True
        )

        if user is None:
            raise ValueError("User not found.")

        existing = session.scalar(
            select(Project.id).where(
                Project.user_id == user_id,
                Project.name == name
            ).limit(1)
        )

        if existing is not None:
            raise ValueError(
                "A project with this name already exists."
            )

        project = Project(
            user_id=user_id,
            name=name,
            description=description or None
        )

        session.add(project)
        session.flush()

        project_id = project.id

        session.commit()

        return project_id


def get_projects(user_id):
    with get_session() as session:
        statement = (
            select(
                Project.id,
                Project.name,
                Project.description,
                Project.created_at,
                func.count(
                    func.distinct(Dataset.id)
                ).label("dataset_count"),
                func.count(
                    Analysis.id
                ).label("analysis_count")
            )
            .select_from(Project)
            .outerjoin(
                Dataset,
                Dataset.project_id == Project.id
            )
            .outerjoin(
                Analysis,
                Analysis.dataset_id == Dataset.id
            )
            .where(Project.user_id == user_id)
            .group_by(
                Project.id,
                Project.name,
                Project.description,
                Project.created_at
            )
            .order_by(
                Project.created_at.desc(),
                Project.id.desc()
            )
        )

        rows = session.execute(
            statement
        ).mappings().all()

        return [dict(row) for row in rows]


def update_project(
    user_id,
    project_id,
    name,
    description=""
):
    name = validate_project_name(name)

    with get_session() as session:
        user = session.get(
            User,
            user_id,
            with_for_update=True
        )

        if user is None:
            raise ValueError("User not found.")

        project = session.scalar(
            select(Project).where(
                Project.id == project_id,
                Project.user_id == user_id
            )
        )

        if project is None:
            raise ValueError("Project not found.")

        duplicate = session.scalar(
            select(Project.id).where(
                Project.user_id == user_id,
                Project.name == name,
                Project.id != project_id
            ).limit(1)
        )

        if duplicate is not None:
            raise ValueError(
                "A project with this name already exists."
            )

        project.name = name
        project.description = description.strip() or None

        session.commit()


def delete_project(user_id, project_id):
    with get_session() as session:
        user = session.get(
            User,
            user_id,
            with_for_update=True
        )

        if user is None:
            raise ValueError("User not found.")

        project = session.scalar(
            select(Project).where(
                Project.id == project_id,
                Project.user_id == user_id
            )
        )

        if project is None:
            raise ValueError("Project not found.")

        dataset_id = session.scalar(
            select(Dataset.id)
            .where(Dataset.project_id == project_id)
            .limit(1)
        )

        if dataset_id is not None:
            raise ValueError(
                "Projects containing datasets "
                "cannot be deleted yet."
            )

        session.delete(project)
        session.commit()
