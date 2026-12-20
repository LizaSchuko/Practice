import pytest
import requests

from modules.gitlab_client import GitLabClient, GitLabError, parse_project_reference


class Response:
    def __init__(self, data, status=200, headers=None, links=None):
        self.data = data
        self.status_code = status
        self.headers = headers or {}
        self.links = links or {}

    def json(self):
        return self.data


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
        self.closed = False

    def get(self, url, **kwargs):
        self.calls.append((url, {**kwargs, "headers": dict(kwargs["headers"])}))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


@pytest.mark.parametrize("reference,expected", [
    ("https://gitlab.com/group/subgroup/project", "group/subgroup/project"),
    ("https://gitlab.com/group/project.git/", "group/project"),
    ("group/project", "group/project"),
    ("123", "123"),
])
def test_project_reference(reference, expected):
    assert parse_project_reference(reference) == expected


@pytest.mark.parametrize("reference", [
    "https://evil.example/group/project",
    "https://gitlab.com.evil.example/group/project",
    "https://gitlab.com@evil.example/group/project",
    "http://gitlab.com/group/project", "https://gitlab.com/group/project/-/merge_requests/1",
    "https://gitlab.com/group/project?token=secret", "group/../project", "",
])
def test_reject_unsafe_reference(reference):
    with pytest.raises(GitLabError):
        parse_project_reference(reference)


def test_token_and_url_encoding():
    session = Session([Response({"id": 5})])
    with GitLabClient("test-token", session=session) as client:
        assert client.project("group/subgroup/project") == {"id": 5}
    url, options = session.calls[0]
    assert url.endswith("/projects/group%2Fsubgroup%2Fproject")
    assert options["headers"]["PRIVATE-TOKEN"] == "test-token"
    assert options["allow_redirects"] is False
    assert "test-token" not in url
    assert session.closed and "PRIVATE-TOKEN" not in client.headers


def test_public_pagination():
    session = Session([Response([{"id": 1}], headers={"X-Next-Page": "2"}),
                       Response([{"id": 2}], headers={"X-Next-Page": ""})])
    with GitLabClient(session=session) as client:
        assert client.merge_requests(5) == [{"id": 1}, {"id": 2}]
    assert session.calls[0][1]["params"]["scope"] == "all"
    assert session.calls[1][1]["params"]["page"] == 2
    assert "PRIVATE-TOKEN" not in session.calls[0][1]["headers"]


def test_link_pagination():
    url = "https://gitlab.com/api/v4/projects/5/merge_requests?page=2&per_page=100"
    session = Session([Response([{"id": 1}], links={"next": {"url": url}}),
                       Response([{"id": 2}])])
    with GitLabClient(session=session) as client:
        assert len(client.merge_requests(5)) == 2
    assert session.calls[1][0] == url


def test_pagination_cannot_forward_token():
    session = Session([Response([{"id": 1}], links={"next": {"url": "https://evil.example/api/v4/projects/5/merge_requests?page=2"}})])
    with GitLabClient("test-token", session=session) as client:
        with pytest.raises(GitLabError, match="unsafe pagination"):
            client.merge_requests(5)
    assert len(session.calls) == 1


@pytest.mark.parametrize("status", [301, 401, 403, 404, 429, 500])
def test_http_errors(status):
    session = Session([Response({"message": "test-token"}, status=status)])
    with GitLabClient("test-token", session=session) as client:
        with pytest.raises(GitLabError) as error:
            client.project("group/project")
    assert error.value.status == status
    assert "test-token" not in str(error.value)


def test_timeout():
    with GitLabClient(session=Session([requests.Timeout()])) as client:
        with pytest.raises(GitLabError, match="time"):
            client.project("group/project")


def test_limit_does_not_return_partial_result():
    with GitLabClient(session=Session([Response([{"id": 1}, {"id": 2}])])) as client:
        with pytest.raises(GitLabError, match="limit"):
            client.get_all("/projects/5/merge_requests", limit=1)


def test_period_queries_include_open_and_deduplicate():
    session = Session([
        Response([{"id": 1}, {"id": 2}], headers={"X-Next-Page": ""}),
        Response([{"id": 2}, {"id": 3}], headers={"X-Next-Page": ""}),
    ])
    with GitLabClient(session=session) as client:
        rows = client.merge_requests(5, period_start="2026-01-01T00:00:00Z",
                                     period_end="2026-02-01T00:00:00Z")
    assert [row["id"] for row in rows] == [1, 2, 3]
    assert session.calls[0][1]["params"]["updated_after"] == "2026-01-01T00:00:00Z"
    assert session.calls[0][1]["params"]["updated_before"] == "2026-02-01T00:00:00Z"
    assert session.calls[1][1]["params"]["state"] == "opened"
    assert "updated_after" not in session.calls[1][1]["params"]


def test_over_250_merge_requests():
    pages = [Response([{"id": i} for i in range(start, start + 100)],
                      headers={"X-Next-Page": str(page + 1) if page < 3 else ""})
             for page, start in enumerate((1, 101, 201), 1)]
    with GitLabClient(session=Session(pages)) as client:
        assert len(client.merge_requests(5)) == 300


def test_rate_limit_retry():
    session = Session([Response({}, status=429, headers={"Retry-After": "0"}),
                       Response({"id": 5})])
    with GitLabClient(session=session) as client:
        assert client.project("group/project") == {"id": 5}
        assert client.request_count == 2


def test_long_rate_limit_fails_immediately():
    session = Session([Response({}, status=429, headers={"Retry-After": "60"})])
    with GitLabClient(session=session) as client:
        with pytest.raises(GitLabError, match="rate limit"):
            client.project("group/project")
        assert client.request_count == 1


def test_diff_patch_ignored():
    session = Session([Response([{"old_path": "a", "new_path": "b", "diff": "large patch"}])])
    with GitLabClient(session=session) as client:
        assert client.diffs(5, 1) == [{"old_path": "a", "new_path": "b"}]


def test_parallel_requests_use_worker_local_sessions(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, get_ident
    from modules import gitlab_client
    sessions = []

    class LocalSession(Session):
        def __init__(self):
            super().__init__([Response({"id": 5})])
            self.owner = get_ident()
            sessions.append(self)

        def get(self, url, **kwargs):
            assert get_ident() == self.owner
            return super().get(url, **kwargs)

    monkeypatch.setattr(gitlab_client.requests, "Session", LocalSession)
    barrier = Barrier(4)
    with GitLabClient("test-token") as client:
        def worker(_):
            barrier.wait(timeout=5)
            return client.project("group/project")
        with ThreadPoolExecutor(max_workers=4) as executor:
            assert list(executor.map(worker, range(4))) == [{"id": 5}] * 4
        assert client.request_count == 4
    assert len(sessions) == 5
    assert all(session.closed for session in sessions)
