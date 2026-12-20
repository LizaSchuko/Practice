"""Read-only, bounded GitLab.com REST API client."""
import re
from time import monotonic, sleep
from threading import Lock, local
from urllib.parse import quote, urljoin, urlsplit

import requests


API_URL = "https://gitlab.com/api/v4"
PAGE_SIZE = 100
MAX_PAGES = 100
MAX_REQUESTS = 6000
MAX_SECONDS = 480
MAX_RETRY_WAIT = 15


class GitLabError(ValueError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def parse_project_reference(reference):
    """Accept an ID, namespace/project, or HTTPS project URL on GitLab.com."""
    reference = reference.strip().rstrip("/")
    if not reference:
        raise GitLabError("Enter a GitLab project URL or ID.")
    if "://" in reference:
        try:
            url = urlsplit(reference)
        except ValueError:
            raise GitLabError("Invalid GitLab project URL.") from None
        if (url.scheme != "https" or url.netloc.lower() != "gitlab.com"
                or url.query or url.fragment):
            raise GitLabError("Use an HTTPS project URL on gitlab.com.")
        reference = url.path.strip("/")
    if reference.isascii() and reference.isdigit():
        return reference
    if reference.endswith(".git"):
        reference = reference[:-4]
    parts = reference.split("/")
    if len(parts) < 2 or any(
        part in (".", "..", "-") or not re.fullmatch(r"[a-zA-Z0-9_.-]+", part)
        for part in parts
    ):
        raise GitLabError("Enter the project root URL, for example gitlab.com/group/project with https://.")
    return "/".join(parts)


class GitLabClient:
    def __init__(self, token="", session=None):
        self.session = session if session is not None else requests.Session()
        self.headers = {"Accept": "application/json"}
        if token:
            token = token.strip()
            if any(char.isspace() for char in token):
                raise GitLabError("The token must not contain whitespace.")
            if token:
                self.headers["PRIVATE-TOKEN"] = token
        self.started = monotonic()
        self.request_count = 0
        self._provided_session = session is not None
        self._local = local()
        self._local.session = self.session
        self._sessions = [self.session]
        self._lock = Lock()
        self._retry_at = 0.0

    def _thread_session(self):
        if self._provided_session:
            return self.session
        if not hasattr(self._local, "session"):
            self._local.session = requests.Session()
            with self._lock:
                self._sessions.append(self._local.session)
        return self._local.session

    def _reserve_request(self):
        while True:
            with self._lock:
                now = monotonic()
                remaining = MAX_SECONDS - (now - self.started)
                wait = max(0, self._retry_at - now)
                if self.request_count >= MAX_REQUESTS or remaining <= wait:
                    raise GitLabError("Import safety limit reached. Choose a shorter period; no partial analysis was saved.")
                if not wait:
                    self.request_count += 1
                    return remaining
            sleep(wait)

    def close(self):
        self.headers.pop("PRIVATE-TOKEN", None)
        for session in self._sessions:
            session.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _get(self, url, params=None):
        # Never forward a token to a user-provided or redirected host.
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc.lower() != "gitlab.com"
                or not parsed.path.startswith("/api/v4/") or parsed.fragment):
            raise GitLabError("An unsafe GitLab API URL was rejected.")
        for attempt in range(3):
            remaining = self._reserve_request()
            try:
                response = self._thread_session().get(
                    url, params=params, headers=self.headers,
                    timeout=(min(5, remaining), min(20, remaining)),
                    allow_redirects=False,
                )
            except requests.Timeout:
                raise GitLabError("GitLab did not respond in time. Try again.") from None
            except requests.RequestException:
                raise GitLabError("Cannot connect to GitLab. Check network access.") from None
            status = response.status_code
            if status == 429:
                retry = response.headers.get("Retry-After", "")
                if not retry.isascii() or not retry.isdigit() or len(retry) > 3:
                    break
                delay = int(retry)
                if delay > MAX_RETRY_WAIT or attempt == 2:
                    break
            elif status in (502, 503, 504) and attempt < 2:
                delay = 2 ** attempt
            else:
                break
            with self._lock:
                self._retry_at = max(self._retry_at, monotonic() + delay)

        errors = {
            401: "GitLab authentication failed. Check your access token.",
            403: "GitLab denied access. Check project permissions and the read_api scope.",
            404: "GitLab resource not found or not accessible. Check the URL and token.",
            429: "GitLab rate limit reached. Please try again later.",
        }
        if status != 200:
            raise GitLabError(errors.get(status, f"GitLab returned HTTP {status}."), status)
        try:
            payload = response.json()
        except ValueError:
            raise GitLabError("GitLab returned invalid JSON.") from None
        return payload, response

    def get_object(self, path):
        payload, _ = self._get(API_URL + path)
        if not isinstance(payload, dict):
            raise GitLabError("Unexpected GitLab object response.")
        return payload

    def get_all(self, path, *, params=None, limit=None, transform=None):
        base_url = API_URL + path
        url = base_url
        query = {**(params or {}), "per_page": PAGE_SIZE, "page": 1}
        page = 1
        items = []
        seen = set()
        for _ in range(MAX_PAGES):
            key = (url, str(query))
            if key in seen:
                raise GitLabError("GitLab pagination repeated a page.")
            seen.add(key)
            payload, response = self._get(url, query)
            if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
                raise GitLabError("Unexpected GitLab list response.")
            items.extend(map(transform, payload) if transform else payload)
            if limit is not None and len(items) > limit:
                raise GitLabError(f"Project exceeds the import limit of {limit} merge requests.")
            next_link = response.links.get("next", {}).get("url")
            next_page = response.headers.get("X-Next-Page")
            if next_link:
                url = urljoin(base_url, next_link)
                # Pagination may change the query, but not the endpoint or host.
                parsed = urlsplit(url)
                if (parsed.scheme != "https" or parsed.netloc.lower() != "gitlab.com"
                        or parsed.path != urlsplit(base_url).path):
                    raise GitLabError("An unsafe pagination link was rejected.")
                query = None
                page += 1
            elif next_page:
                try:
                    candidate = int(next_page)
                except ValueError:
                    raise GitLabError("Invalid GitLab pagination header.") from None
                if candidate <= page:
                    raise GitLabError("GitLab pagination repeated a page.")
                page = candidate
                url = base_url
                query = {**(params or {}), "per_page": PAGE_SIZE, "page": page}
            elif next_page == "" or len(payload) < PAGE_SIZE:
                return items
            else:
                # Some GitLab.com responses omit pagination headers.
                page += 1
                url = base_url
                query = {**(params or {}), "per_page": PAGE_SIZE, "page": page}
        raise GitLabError("GitLab pagination limit reached; no partial analysis was saved.")

    def project(self, reference):
        return self.get_object("/projects/" + quote(parse_project_reference(reference), safe=""))

    def merge_requests(self, project_id, *, period_start=None, period_end=None):
        path = f"/projects/{project_id}/merge_requests"
        params = {"scope": "all", "state": "all", "order_by": "created_at", "sort": "asc"}
        if period_start is None and period_end is None:
            return self.get_all(path, params=params)
        if not period_start or not period_end:
            raise GitLabError("Both period bounds are required.")
        selected = self.get_all(path, params={
            **params, "updated_after": period_start, "updated_before": period_end,
        })
        opened = self.get_all(path, params={**params, "state": "opened"})
        # Duplicate IDs within a single query indicate unstable pagination.
        for rows in (selected, opened):
            ids = [row.get("id") for row in rows]
            if len(set(ids)) != len(ids):
                raise GitLabError("Duplicate merge request returned by GitLab; try importing again.")
        by_id = {row.get("id"): row for row in selected}
        by_id.update({row.get("id"): row for row in opened})
        return list(by_id.values())

    def merge_request(self, project_id, iid):
        return self.get_object(f"/projects/{project_id}/merge_requests/{iid}")

    def discussions(self, project_id, iid):
        return self.get_all(f"/projects/{project_id}/merge_requests/{iid}/discussions")

    def diffs(self, project_id, iid):
        return self.get_all(
            f"/projects/{project_id}/merge_requests/{iid}/diffs",
            transform=lambda row: {key: row.get(key) for key in ("old_path", "new_path")},
        )

    def state_events(self, project_id, iid):
        return self.get_all(f"/projects/{project_id}/merge_requests/{iid}/resource_state_events")
