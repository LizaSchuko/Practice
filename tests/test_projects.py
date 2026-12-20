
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
    get_analysis_history,
    get_saved_analysis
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



def test_confirmed_project_deletion_removes_only_its_data(users):
    owner, other_user = users
    project_id = create_project(owner, "Delete me")
    keep_id = create_project(owner, "Keep me")
    other_id = create_project(other_user, "Other user's project")
    deleted_ids = [
        save_analysis(owner, f"test-{i}.json", {"merge_requests": []},
                      {"merge_requests": 0}, project_id=project_id)
        for i in range(2)
    ]
    keep_analysis = save_analysis(owner, "keep.json", {"merge_requests": []},
                                  {"merge_requests": 0}, project_id=keep_id)
    other_analysis = save_analysis(other_user, "other.json", {"merge_requests": []},
                                   {"merge_requests": 0}, project_id=other_id)

    removed = delete_project(owner, project_id, delete_contents=True)
    assert set(removed) == set(deleted_ids)
    assert {project["id"] for project in get_projects(owner)} == {keep_id}
    assert [record["id"] for record in get_analysis_history(owner)] == [keep_analysis]
    assert get_saved_analysis(owner, keep_analysis) is not None
    assert get_saved_analysis(other_user, other_analysis) is not None

    with get_session() as session:
        assert session.get(Project, project_id) is None
        assert session.scalar(select(Dataset.id).where(Dataset.project_id == project_id)) is None
        assert session.scalar(select(Analysis.id).where(Analysis.id.in_(deleted_ids))) is None


def test_foreign_project_deletion_with_confirmation(users):
    owner, other_user = users
    project_id = create_project(owner, "Private")
    analysis_id = save_analysis(owner, "private.json", {"merge_requests": []},
                                 {"merge_requests": 0}, project_id=project_id)

    with pytest.raises(ValueError):
        delete_project(other_user, project_id, delete_contents=True)

    assert get_saved_analysis(owner, analysis_id) is not None


def test_history_metadata_is_per_analysis(users):
    owner, other_user = users
    project_id = create_project(owner, "History")
    ids = []
    for threshold, overdue in [(48, 37), (1000, 17)]:
        result = {
            "kind": "team_analysis",
            "parameters": {"as_of": "2026-05-01T00:00:00Z", "threshold_hours": threshold},
            "merge_requests": 240,
            "dependencies": {"dependencies": [{"source": 1, "target": 2}]},
            "blocking": {"metrics": {"blocked_mr_count": 7}},
            "conflicts": {"metrics": {"active_conflicts": 49}},
            "review": {"metrics": {"overdue_review_mrs": overdue}},
        }
        ids.append(save_analysis(owner, "dataset.json", {"merge_requests": []},
                                 result, project_id=project_id))

    records = {record["id"]: record for record in get_analysis_history(owner)}
    assert records[ids[0]]["threshold_hours"] == 48
    assert records[ids[1]]["threshold_hours"] == 1000
    assert records[ids[0]]["overdue_count"] == 37
    assert records[ids[1]]["overdue_count"] == 17
    for record in records.values():
        assert record["snapshot"] == "2026-05-01T00:00:00Z"
        assert record["merge_request_count"] == 240
        assert record["dependency_count"] == 1
        assert record["blocked_count"] == 7
        assert record["overlap_count"] == 49
        assert "content" not in record and "result" not in record
    assert get_analysis_history(other_user) == []


def test_history_metadata_for_legacy_summary(users):
    owner = users[0]
    save_analysis(owner, "legacy.json", {"merge_requests": []},
                  {"kind": "dataset_summary", "merge_requests": 0})
    row = get_analysis_history(owner)[0]
    assert row["merge_request_count"] == 0
    for field in ("snapshot", "threshold_hours", "dependency_count", "blocked_count",
                  "overlap_count", "overdue_count"):
        assert row[field] is None
