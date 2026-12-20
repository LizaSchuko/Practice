from copy import deepcopy
from datetime import datetime

import pytest

from modules.analysis_data import normalize_dataset
from modules.gitlab_client import GitLabError
from modules.gitlab_loader import import_gitlab_project
from modules.pipeline import run_analysis


def actor(id):
    return {"id": id, "username": f"user{id}", "name": f"User {id}", "email": "not-needed@example.com"}


def mr(iid):
    return {"id": 100 + iid, "iid": iid, "project_id": 5,
            "author": actor(iid), "title": f"MR {iid}",
            "description": "Blocked by !1" if iid == 2 else "",
            "state": "opened", "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-03T00:00:00Z", "merged_at": None,
            "labels": [], "changes_count": "1"}


def note(id, person, timestamp, system=False):
    return {"id": id, "author": actor(person), "created_at": timestamp,
            "body": "Review comment", "system": system, "resolvable": True}


class FakeGitLab:
    def project(self, reference):
        return {"id": 5, "path_with_namespace": "group/project", "name": "Project", "path": "project"}

    def merge_requests(self, project_id):
        return [mr(1), mr(2)]

    def merge_request(self, project_id, iid):
        return mr(iid)

    def discussions(self, project_id, iid):
        if iid == 2:
            return []
        return [{"id": "discussion1", "notes": [
            note(1, 1, "2026-01-01T00:10:00Z"),
            note(2, 2, "2026-01-01T00:20:00Z", True),
            note(3, 2, "2026-01-02T00:00:00.001Z"),
            note(4, 2, "2026-01-02T00:00:00Z"),
        ]}]

    def diffs(self, project_id, iid):
        return [{"old_path": "shared.py", "new_path": "shared.py", "diff": "do not store patch content"}]

    def state_events(self, project_id, iid):
        return []


def test_import_matches_existing_pipeline():
    calls = []
    name, dataset = import_gitlab_project("group/project", client=FakeGitLab(),
                                          progress=lambda done, total: calls.append((done, total)))
    assert name == "GitLab · group/project"
    assert calls == [(0, 2), (1, 2), (2, 2)]
    assert len(dataset["users"]) == 2
    assert all(user["actor_type"] == "unknown" and "email" not in user for user in dataset["users"])
    assert dataset["merge_requests"][0]["first_review_at"] == "2026-01-02T00:00:00Z"
    assert dataset["merge_requests"][1]["first_review_at"] is None
    assert "do not store patch content" not in str(dataset)
    normalized = normalize_dataset(dataset)
    assert normalized["merge_requests"][0]["changed_files"] == ["shared.py"]
    assert len(normalized["merge_requests"][0]["notes"]) == 4
    snapshot = dataset["gitlab_import"]["snapshot"]
    assert datetime.fromisoformat(snapshot).utcoffset() is not None
    result = run_analysis(normalized, as_of=snapshot, threshold_hours=48)
    assert result["kind"] == "team_analysis"
    assert len(result["dependencies"]["dependencies"]) == 1
    assert result["blocking"]["metrics"]["blocked_mr_count"] == 1
    assert result["conflicts"]["metrics"]["active_conflicts"] == 1
    assert result["review"]["metrics"]["overdue_review_mrs"] == 1


def test_closed_date_and_late_comment():
    class Closed(FakeGitLab):
        def merge_request(self, project_id, iid):
            return {**mr(iid), "state": "closed"}

        def state_events(self, project_id, iid):
            return [{"state": "closed", "created_at": "2026-01-01T12:00:00Z"}]
    _, data = import_gitlab_project("group/project", client=Closed())
    assert data["merge_requests"][0]["closed_at"] == "2026-01-01T12:00:00Z"
    assert data["merge_requests"][0]["first_review_at"] is None


def test_diff_limit_warning_and_rename():
    class Renamed(FakeGitLab):
        def merge_request(self, project_id, iid):
            return {**mr(iid), "changes_count": "1000+"}

        def diffs(self, project_id, iid):
            return [{"old_path": "old.py", "new_path": "new.py"}]
    _, data = import_gitlab_project("group/project", client=Renamed())
    assert data["merge_requests"][0]["files"] == ["new.py", "old.py"]
    assert len(data["gitlab_import"]["warnings"]) == 2


def test_empty_project():
    class Empty(FakeGitLab):
        def merge_requests(self, project_id):
            return []
    with pytest.raises(GitLabError, match="no merge requests"):
        import_gitlab_project("group/project", client=Empty())


def test_failed_import_is_not_partial():
    class Failed(FakeGitLab):
        def diffs(self, project_id, iid):
            if iid == 2:
                raise GitLabError("denied", 403)
            return super().diffs(project_id, iid)
    with pytest.raises(GitLabError):
        import_gitlab_project("group/project", token="test-token", client=Failed())


def test_streamlit_guest_import(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import gitlab_loader

    name, dataset = import_gitlab_project("group/project", client=FakeGitLab())
    monkeypatch.setattr(gitlab_loader, "import_gitlab_project",
                        lambda *args: (name, deepcopy(dataset)))

    app = AppTest.from_file("../app.py", default_timeout=20)
    app.switch_page("views/new_analysis.py").run()
    assert not app.exception
    app.radio[0].set_value("Import from GitLab").run()
    app.text_input[0].set_value("https://gitlab.com/group/project")
    app.text_input[1].set_value("test-token")
    next(button for button in app.button if button.label == "Import and analyze").click().run()
    assert not app.exception
    assert app.session_state["current_analysis"]["saved_id"] is None
    assert app.session_state["current_analysis"]["result"]["parameters"]["as_of"] == dataset["gitlab_import"]["snapshot"]
    assert "test-token" not in repr(app.session_state["loaded_dataset"])

    app.switch_page("views/risks.py").run()
    assert not app.exception
    assert len(app.dataframe) == 3


def test_streamlit_account_saves_import(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import gitlab_loader, history, projects

    name, dataset = import_gitlab_project("group/project", client=FakeGitLab())
    monkeypatch.setattr(gitlab_loader, "import_gitlab_project",
                        lambda *args: (name, deepcopy(dataset)))
    monkeypatch.setattr(projects, "get_projects", lambda user_id: [])
    saved = []
    def save(**kwargs):
        saved.append(kwargs)
        return 42
    monkeypatch.setattr(history, "save_analysis", save)
    app = AppTest.from_file("../app.py", default_timeout=20)
    app.session_state["current_user"] = {"id": 8, "username": "qa"}
    app.switch_page("views/new_analysis.py").run()
    app.radio[0].set_value("Import from GitLab").run()
    app.text_input[0].set_value("https://gitlab.com/group/project")
    app.text_input[1].set_value("test-token")
    next(button for button in app.button if button.label == "Import and analyze").click().run()
    assert not app.exception
    assert app.session_state["current_analysis"]["saved_id"] == 42
    assert len(saved) == 1
    assert saved[0]["user_id"] == 8
    assert saved[0]["content"] == dataset
    assert "test-token" not in repr(saved)


def test_anonymous_partial_import_does_not_invent_review_status():
    class Restricted(FakeGitLab):
        def discussions(self, project_id, iid):
            raise GitLabError("denied", 401)
        def diffs(self, project_id, iid):
            if iid == 2:
                raise GitLabError("denied", 403)
            return super().diffs(project_id, iid)
    _, data = import_gitlab_project("group/project", client=Restricted())
    normalized = normalize_dataset(data)
    assert normalized["merge_requests"][1]["files_known"] is False
    assert len(data["gitlab_import"]["warnings"]) == 3
    result = run_analysis(normalized, data["gitlab_import"]["snapshot"], 48)
    assert result["gitlab_coverage"]["missing_reviews"] == 2
    assert result["gitlab_coverage"]["missing_files"] == 1
    assert result["review"]["metrics"]["unknown_review_mrs"] == 2
    assert result["review"]["metrics"]["waiting_mrs"] == 0
    assert result["review"]["metrics"]["overdue_review_mrs"] == 0
    assert len(result["dependencies"]["dependencies"]) == 1  # description still available
    assert result["conflicts"]["metrics"]["active_conflicts"] == 0
    assert not any(r["rule_id"] == "overdue_review" for r in result["recommendations"])
    from components.gitlab_notice import gitlab_metric
    assert gitlab_metric(result, "review", 0) == "—"
    assert gitlab_metric(result, "overlap", 0) == 0


def test_token_rejected_is_not_silently_anonymous():
    class Denied(FakeGitLab):
        def discussions(self, project_id, iid):
            raise GitLabError("denied", 401)
    with pytest.raises(GitLabError):
        import_gitlab_project("group/project", token="test-token", client=Denied())


def test_anonymous_completion_date_unavailable():
    class Closed(FakeGitLab):
        def merge_request(self, project_id, iid):
            return {**mr(iid), "state": "closed"}
        def state_events(self, project_id, iid):
            raise GitLabError("denied", 401)
    _, data = import_gitlab_project("group/project", client=Closed())
    result = run_analysis(normalize_dataset(data), data["gitlab_import"]["snapshot"], 48)
    assert result["gitlab_coverage"]["missing_completion"] == 2
    assert result["conflicts"]["metrics"]["active_conflicts"] == 0
    assert result["review"]["metrics"]["unknown_review_mrs"] == 2


def test_temporary_error_not_treated_as_missing_access():
    class Temporary(FakeGitLab):
        def discussions(self, project_id, iid):
            raise GitLabError("rate limit", 429)
    with pytest.raises(GitLabError, match="rate limit"):
        import_gitlab_project("group/project", client=Temporary())


def test_four_open_requests_produce_six_pairs_not_closed_requests():
    records = [mr(i) for i in range(1, 5)]
    records += [{**mr(5), "state": "closed"}, {**mr(6), "state": "closed"},
                {**mr(7), "state": "merged"},
                {**mr(8), "state": "closed", "closed_at": "2026-01-03T00:00:00Z"}]
    for record in records:
        record["files"] = ["shared.py"]
    data = normalize_dataset({"merge_requests": records})
    result = run_analysis(data, "2026-02-01T00:00:00Z", 48)
    conflicts = result["conflicts"]["conflicts"]
    active = [row for row in conflicts if row["is_active"]]
    assert len(active) == 6
    assert all(row["mr_a_id"] in range(101, 105) and row["mr_b_id"] in range(101, 105) for row in active)
    assert len([row for row in conflicts if not row["is_active"]]) == 4
    assert len([row for row in result["recommendations"] if row["rule_id"] == "parallel_file_changes"]) == 6


def test_empty_import_preserves_existing_analysis(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import gitlab_loader
    name, dataset = import_gitlab_project("group/project", client=FakeGitLab())
    def importer(reference, *_):
        if reference == "empty":
            raise GitLabError("This GitLab project has no merge requests to analyze.")
        return name, deepcopy(dataset)
    monkeypatch.setattr(gitlab_loader, "import_gitlab_project", importer)
    app = AppTest.from_file("../app.py", default_timeout=20)
    app.switch_page("views/new_analysis.py").run()
    app.radio[0].set_value("Import from GitLab").run()
    for reference in ("group/project", "empty"):
        app.text_input[0].set_value(reference)
        next(button for button in app.button if button.label == "Import and analyze").click().run()
    assert not app.exception
    assert app.session_state["loaded_dataset"]["name"] == name
    assert app.session_state["current_analysis"]["result"]["merge_requests"] == 2
    assert any("no merge requests" in error.value for error in app.error)


def test_open_legacy_gitlab_history_recalculates_without_reimport(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import history, projects
    from datetime import timezone
    _, data = import_gitlab_project("group/project", client=FakeGitLab())
    data["merge_requests"][1]["state"] = "closed"
    data["gitlab_import"]["warnings"] = ["MR !2: closing time unavailable."]
    result = run_analysis(normalize_dataset(data), data["gitlab_import"]["snapshot"], 48)
    old = deepcopy(result)
    old.pop("gitlab_analysis_version")
    old.pop("gitlab_coverage")
    old["conflicts"]["metrics"]["active_conflicts"] = 99
    now = datetime.now(timezone.utc)
    saved = {"id": 42, "filename": "GitLab · group/project", "project_id": None,
             "created_at": now, "content": data, "result": old}
    record = {"id": 42, "filename": saved["filename"], "project_id": None,
              "project_name": "My workspace", "created_at": now, "report_kind": "team_analysis",
              "snapshot": result["parameters"]["as_of"], "threshold_hours": 48,
              "merge_request_count": 2, "dependency_count": 1, "blocked_count": 0,
              "overlap_count": 99, "overdue_count": 1, "is_gitlab": True}
    monkeypatch.setattr(history, "get_analysis_history", lambda uid: [record])
    monkeypatch.setattr(history, "get_saved_analysis", lambda uid, aid: deepcopy(saved))
    monkeypatch.setattr(projects, "get_projects", lambda uid: [])
    app = AppTest.from_file("../app.py", default_timeout=20)
    app.session_state["current_user"] = {"id": 8, "username": "qa"}
    app.switch_page("views/history.py").run()
    next(button for button in app.button if button.label == "Open analysis").click().run()
    app.switch_page("views/new_analysis.py").run()
    assert not app.exception
    recovered = app.session_state["current_analysis"]
    assert recovered["history_recomputed"] is True
    assert recovered["result"]["conflicts"]["metrics"]["active_conflicts"] == 0
    assert recovered["result"]["parameters"] == result["parameters"]
    assert app.session_state["loaded_dataset"]["data"]["gitlab_import"]["warnings"] == data["gitlab_import"]["warnings"]
    assert saved["result"]["conflicts"]["metrics"]["active_conflicts"] == 99
    app.switch_page("views/risks.py").run()
    assert not app.exception
    assert any("limited metadata" in warning.value for warning in app.warning)


def test_partial_import_ui_marks_review_metrics_unavailable(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import gitlab_loader
    class Restricted(FakeGitLab):
        def discussions(self, project_id, iid):
            raise GitLabError("denied", 401)
    name, dataset = import_gitlab_project("group/project", client=Restricted())
    monkeypatch.setattr(gitlab_loader, "import_gitlab_project", lambda *args: (name, deepcopy(dataset)))
    app = AppTest.from_file("../app.py", default_timeout=20)
    app.switch_page("views/new_analysis.py").run()
    app.radio[0].set_value("Import from GitLab").run()
    app.text_input[0].set_value("group/project")
    next(button for button in app.button if button.label == "Import and analyze").click().run()
    assert not app.exception
    app.switch_page("views/overview.py").run()
    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Overdue reviews"] == "—"
    assert metrics["Waiting for review"] == "—"
    app.switch_page("views/risks.py").run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Overdue reviews"] == "—"
    assert any("review information is missing" in info.value for info in app.info)


def test_parallel_import_large_scope():
    class Large(FakeGitLab):
        def merge_requests(self, project_id, **kwargs):
            assert kwargs["period_start"] == "2026-01-01T00:00:00Z"
            return [mr(i) for i in range(1, 301)]

        def discussions(self, project_id, iid):
            return []

        def diffs(self, project_id, iid):
            return [{"old_path": f"{iid}.py", "new_path": f"{iid}.py"}]

    from threading import get_ident
    caller = get_ident()
    progress = []
    def on_progress(done, total):
        assert get_ident() == caller
        progress.append((done, total))
    _, data = import_gitlab_project("group/project", client=Large(), workers=4,
                                  period_start="2026-01-01T00:00:00Z",
                                  period_end="2026-02-01T00:00:00Z", progress=on_progress)
    assert len(data["merge_requests"]) == 300
    assert [row["iid"] for row in data["merge_requests"]] == list(range(1, 301))
    assert data["gitlab_import"]["selection"]["include_open"]
    assert progress == [(i, 300) for i in range(301)]
    result = run_analysis(normalize_dataset(data), data["gitlab_import"]["snapshot"], 48)
    assert result["gitlab_coverage"]["total_mrs"] == 300


def test_invalid_period():
    with pytest.raises(GitLabError, match="valid import period"):
        import_gitlab_project("group/project", client=FakeGitLab(),
                              period_start="2026-02-01T00:00:00Z",
                              period_end="2026-01-01T00:00:00Z")


def test_dataset_budget(monkeypatch):
    from modules import gitlab_loader
    monkeypatch.setattr(gitlab_loader, "MAX_DATASET_BYTES", 100)
    with pytest.raises(GitLabError, match="20 MB"):
        import_gitlab_project("group/project", client=FakeGitLab())


def test_custom_period_ui(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from modules import gitlab_loader
    from datetime import date
    name, dataset = import_gitlab_project("group/project", client=FakeGitLab())
    calls = []
    def importer(*args):
        calls.append(args)
        return name, deepcopy(dataset)
    monkeypatch.setattr(gitlab_loader, "import_gitlab_project", importer)
    app = AppTest.from_file("../app.py", default_timeout=20)
    app.switch_page("views/new_analysis.py").run()
    app.radio[0].set_value("Import from GitLab").run()
    next(w for w in app.selectbox if w.label == "Analysis period (UTC)").set_value("Custom period").run()
    next(w for w in app.date_input if w.label == "From (UTC)").set_value(date(2025, 1, 1))
    next(w for w in app.date_input if w.label == "Through (UTC)").set_value(date(2025, 1, 31))
    app.text_input[0].set_value("group/project")
    next(w for w in app.button if w.label == "Import and analyze").click().run()
    assert not app.exception
    assert calls[0][3:] == ("2025-01-01T00:00:00+00:00", "2025-01-31T23:59:59.999999+00:00")
