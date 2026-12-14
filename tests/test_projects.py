
from uuid import uuid4

import pytest
from sqlalchemy import select, delete, text

from modules.database import (
    get_session,
    get_database_url
)
from modules.auth import register_user

from modules.models import (
    User,
    Project,
    Dataset,
    Analysis
)

from modules.projects import (
    create_project,
    get_projects,
    update_project,
    delete_project
)

from modules.history import (
    save_analysis,
    get_analysis_history
)


@pytest.fixture
def users():
    if get_database_url().database != "mergeflow_test":
        pytest.skip(
            "Project tests require mergeflow_test."
        )

    with get_session() as session:
        database_name = session.scalar(
            text("SELECT current_database()")
        )

    if database_name != "mergeflow_test":
        pytest.fail("Incorrect test database.")

    user_ids = []

    try:
        for _ in range(2):
            user_id = register_user(
                "test_" + uuid4().hex[:16],
                "SecureTestPassword123"
            )

            user_ids.append(user_id)

        yield user_ids

    finally:
        if user_ids:
            with get_session() as session:
                project_ids = select(Project.id).where(
                    Project.user_id.in_(user_ids)
                )

                dataset_ids = select(Dataset.id).where(
                    Dataset.project_id.in_(project_ids)
                )

                session.execute(
                    delete(Analysis).where(
                        Analysis.dataset_id.in_(dataset_ids)
                    )
                )

                session.execute(
                    delete(Dataset).where(
                        Dataset.project_id.in_(project_ids)
                    )
                )

                session.execute(
                    delete(Project).where(
                        Project.user_id.in_(user_ids)
                    )
                )

                session.execute(
                    delete(User).where(
                        User.id.in_(user_ids)
                    )
                )

                session.commit()


def test_create_project(users):
    user_id = users[0]

    project_id = create_project(
        user_id,
        "Backend",
        "Backend development"
    )

    projects = get_projects(user_id)

    assert len(projects) == 1
    assert projects[0]["id"] == project_id
    assert projects[0]["name"] == "Backend"
    assert projects[0]["analysis_count"] == 0


def test_update_project(users):
    user_id = users[0]

    project_id = create_project(
        user_id,
        "Old name"
    )

    update_project(
        user_id,
        project_id,
        "New name",
        "New description"
    )

    project = get_projects(user_id)[0]

    assert project["name"] == "New name"
    assert project["description"] == "New description"


def test_duplicate_project(users):
    user_id = users[0]

    create_project(user_id, "Backend")

    with pytest.raises(ValueError):
        create_project(user_id, "Backend")


def test_project_isolation(users):
    first_user, second_user = users

    create_project(first_user, "Private project")

    assert get_projects(second_user) == []


def test_foreign_project_update(users):
    first_user, second_user = users

    project_id = create_project(
        first_user,
        "Private project"
    )

    with pytest.raises(ValueError):
        update_project(
            second_user,
            project_id,
            "New name"
        )


def test_analysis_project_assignment(users):
    user_id = users[0]

    project_id = create_project(
        user_id,
        "Backend"
    )

    analysis_id = save_analysis(
        user_id,
        "test.json",
        {"merge_requests": []},
        {"merge_requests": 0},
        project_id=project_id
    )

    records = get_analysis_history(
        user_id,
        project_id
    )

    assert len(records) == 1
    assert records[0]["id"] == analysis_id
    assert records[0]["project_id"] == project_id

    project = get_projects(user_id)[0]

    assert project["analysis_count"] == 1
    assert project["dataset_count"] == 1


def test_foreign_project_analysis(users):
    first_user, second_user = users

    project_id = create_project(
        first_user,
        "Private project"
    )

    with pytest.raises(ValueError):
        save_analysis(
            second_user,
            "test.json",
            {"merge_requests": []},
            {"merge_requests": 0},
            project_id=project_id
        )


def test_delete_empty_project(users):
    user_id = users[0]

    project_id = create_project(
        user_id,
        "Temporary project"
    )

    delete_project(user_id, project_id)

    assert get_projects(user_id) == []


def test_delete_project_with_analyses(users):
    user_id = users[0]

    project_id = create_project(
        user_id,
        "Important project"
    )

    save_analysis(
        user_id,
        "test.json",
        {"merge_requests": []},
        {"merge_requests": 0},
        project_id=project_id
    )

    with pytest.raises(ValueError):
        delete_project(user_id, project_id)

    assert len(get_projects(user_id)) == 1


def test_foreign_project_deletion(users):
    first_user, second_user = users

    project_id = create_project(
        first_user,
        "Private project"
    )

    with pytest.raises(ValueError):
        delete_project(
            second_user,
            project_id
        )
