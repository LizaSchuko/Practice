
from sqlalchemy import case, func, select

from modules.database import get_session
from modules.models import (
    User,
    Project,
    Dataset,
    Analysis
)


def save_analysis(
    user_id,
    filename,
    content,
    result,
    project_name="My workspace",
    *,
    project_id=None
):
    with get_session() as session:
        user = session.get(
            User,
            user_id,
            with_for_update=True
        )

        if user is None:
            raise ValueError("User not found.")

        if project_id is not None:
            project = session.scalar(
                select(Project).where(
                    Project.id == project_id,
                    Project.user_id == user_id
                )
            )

            if project is None:
                raise ValueError("Project not found.")

        else:
            project = session.scalar(
                select(Project)
                .where(
                    Project.user_id == user_id,
                    Project.name == project_name
                )
                .order_by(Project.id)
                .limit(1)
            )

            if project is None:
                project = Project(
                    user_id=user_id,
                    name=project_name
                )

                session.add(project)
                session.flush()

        dataset = Dataset(
            project_id=project.id,
            filename=filename,
            content=content
        )

        session.add(dataset)
        session.flush()

        analysis = Analysis(
            dataset_id=dataset.id,
            result=result
        )

        session.add(analysis)
        session.flush()

        analysis_id = analysis.id

        session.commit()

        return analysis_id


def get_analysis_history(user_id, project_id=None):
    with get_session() as session:
        # Select only the metadata needed for the history cards, not the
        # original JSON dataset or the full saved analytical report.
        report = Analysis.result
        dependency_rows = report["dependencies"]["dependencies"]
        dependency_count = case(
            (func.jsonb_typeof(dependency_rows) == "array",
             func.jsonb_array_length(dependency_rows)),
            else_=None
        ).label("dependency_count")

        statement = (
            select(
                Analysis.id,
                Analysis.created_at,
                Dataset.filename,
                Project.id.label("project_id"),
                Project.name.label("project_name"),
                report["kind"].label("report_kind"),
                (func.jsonb_typeof(Dataset.content["gitlab_import"]) == "object").label("is_gitlab"),
                report["gitlab_analysis_version"].label("gitlab_analysis_version"),
                report["gitlab_coverage"].label("gitlab_coverage"),
                report["parameters"]["as_of"].label("snapshot"),
                report["parameters"]["threshold_hours"].label("threshold_hours"),
                report["merge_requests"].label("merge_request_count"),
                dependency_count,
                report["blocking"]["metrics"]["blocked_mr_count"].label("blocked_count"),
                report["conflicts"]["metrics"]["active_conflicts"].label("overlap_count"),
                report["review"]["metrics"]["overdue_review_mrs"].label("overdue_count")
            )
            .select_from(Analysis)
            .join(
                Dataset,
                Analysis.dataset_id == Dataset.id
            )
            .join(
                Project,
                Dataset.project_id == Project.id
            )
            .where(Project.user_id == user_id)
        )

        if project_id is not None:
            statement = statement.where(
                Project.id == project_id
            )

        statement = statement.order_by(
            Analysis.created_at.desc(),
            Analysis.id.desc()
        )

        rows = session.execute(
            statement
        ).mappings().all()

        return [dict(row) for row in rows]


def get_saved_analysis(user_id, analysis_id):
    with get_session() as session:
        statement = (
            select(
                Analysis.id,
                Analysis.result,
                Analysis.created_at,
                Dataset.filename,
                Dataset.content,
                Project.id.label("project_id"),
                Project.name.label("project_name")
            )
            .select_from(Analysis)
            .join(
                Dataset,
                Analysis.dataset_id == Dataset.id
            )
            .join(
                Project,
                Dataset.project_id == Project.id
            )
            .where(
                Project.user_id == user_id,
                Analysis.id == analysis_id
            )
        )

        row = session.execute(
            statement
        ).mappings().one_or_none()

        if row is None:
            return None

        return dict(row)


