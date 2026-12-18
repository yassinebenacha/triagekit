import io
import json

from triagekit.gh import GitHubClient


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_client_sends_user_agent_and_parses_json():
    seen = {}

    def opener(req, timeout=0):
        seen["ua"] = req.headers.get("User-agent")
        return FakeResp({"ok": True})

    c = GitHubClient(token=None, opener=opener)
    assert c.get("/x", {"a": "b"}) == {"ok": True}
    assert seen["ua"] == "triagekit"


def test_client_uses_token_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    seen = {}

    def opener(req, timeout=0):
        seen["auth"] = req.headers.get("Authorization")
        return FakeResp({})

    GitHubClient(opener=opener).get("/x")
    assert seen["auth"] == "Bearer env-token"


def _http_error(code, headers=None):
    import urllib.error
    return urllib.error.HTTPError("https://api.github.com/x", code, "err",
                                  headers or {}, io.BytesIO(b'{"message":"rate limited"}'))


def test_retries_after_retry_after_header():
    calls = []
    slept = []

    def opener(req, timeout=0):
        calls.append(1)
        if len(calls) == 1:
            raise _http_error(403, {"Retry-After": "2"})
        return FakeResp({"ok": True})

    c = GitHubClient(token=None, opener=opener, sleep=slept.append)
    assert c.get("/x") == {"ok": True}
    assert slept == [2.0]
    assert len(calls) == 2


def test_waits_for_rate_limit_reset():
    import time
    calls = []
    slept = []

    def opener(req, timeout=0):
        calls.append(1)
        if len(calls) == 1:
            raise _http_error(403, {"X-RateLimit-Remaining": "0",
                                    "X-RateLimit-Reset": str(int(time.time()) + 5)})
        return FakeResp({})

    GitHubClient(opener=opener, sleep=slept.append).get("/x")
    assert 0 <= slept[0] <= 60


def test_gives_up_after_max_retries():
    import pytest
    from triagekit.gh import GitHubError

    def opener(req, timeout=0):
        raise _http_error(429, {})

    slept = []
    c = GitHubClient(opener=opener, sleep=slept.append, max_retries=2)
    with pytest.raises(GitHubError, match="rate limited, gave up"):
        c.get("/x")
    assert len(slept) == 2


def test_network_errors_and_timeouts_become_github_errors():
    import socket
    import urllib.error
    import pytest
    from triagekit.gh import GitHubError

    for exc in (urllib.error.URLError("getaddrinfo failed"), socket.timeout("timed out"),
                TimeoutError(), ConnectionResetError("reset by peer")):
        def opener(req, timeout=0, exc=exc):
            raise exc
        with pytest.raises(GitHubError, match="GET /x failed: "):
            GitHubClient(opener=opener).get("/x")


def test_dropped_connection_mid_response_becomes_github_error():
    import http.client
    import pytest
    from triagekit.gh import GitHubError

    class Dropped(FakeResp):
        def read(self):
            raise http.client.IncompleteRead(b"{")

    with pytest.raises(GitHubError, match="failed"):
        GitHubClient(opener=lambda req, timeout=0: Dropped(None)).get("/x")


def test_non_json_body_becomes_github_error_and_empty_body_is_none():
    import pytest
    from triagekit.gh import GitHubError

    class Raw(FakeResp):
        def __init__(self, raw):
            self._raw = raw

        def read(self):
            return self._raw

    with pytest.raises(GitHubError, match="not JSON"):
        GitHubClient(opener=lambda req, timeout=0: Raw(b"<html>proxy error</html>")).get("/x")
    assert GitHubClient(opener=lambda req, timeout=0: Raw(b"")).get("/x") is None


def test_api_base_comes_from_github_api_url(monkeypatch):
    seen = {}

    def opener(req, timeout=0):
        seen["url"] = req.full_url
        return FakeResp({})

    monkeypatch.setenv("GITHUB_API_URL", "https://ghe.example.com/api/v3")
    GitHubClient(token="t", opener=opener).get("/repos/o/r")
    assert seen["url"] == "https://ghe.example.com/api/v3/repos/o/r"
    monkeypatch.delenv("GITHUB_API_URL")
    GitHubClient(token="t", opener=opener).get("/repos/o/r")
    assert seen["url"] == "https://api.github.com/repos/o/r"


def test_post_and_patch_send_json(monkeypatch):
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    seen = []

    def opener(req, timeout=0):
        seen.append((req.get_method(), req.full_url, json.loads(req.data), req.headers["Content-type"]))
        return FakeResp({"id": 1})

    c = GitHubClient(token="t", opener=opener)
    assert c.post("/repos/o/r/issues/1/comments", {"body": "hi"}) == {"id": 1}
    c.patch("/repos/o/r/issues/comments/9", {"body": "new"})
    assert seen == [
        ("POST", "https://api.github.com/repos/o/r/issues/1/comments", {"body": "hi"}, "application/json"),
        ("PATCH", "https://api.github.com/repos/o/r/issues/comments/9", {"body": "new"}, "application/json"),
    ]


def test_transient_503_is_retried_then_reported():
    import pytest
    from triagekit.gh import GitHubError
    calls, slept = [], []

    def flaky(req, timeout=0):
        calls.append(1)
        if len(calls) == 1:
            raise _http_error(503)
        return FakeResp({"ok": True})

    assert GitHubClient(opener=flaky, sleep=slept.append).get("/x") == {"ok": True}
    assert slept == [2.0]

    def down(req, timeout=0):
        raise _http_error(502)

    with pytest.raises(GitHubError, match="GitHub unavailable, gave up") as info:
        GitHubClient(opener=down, sleep=lambda s: None).get("/x")
    assert info.value.status == 502


def test_plain_http_error_is_not_retried():
    import pytest
    from triagekit.gh import GitHubError

    calls = []

    def opener(req, timeout=0):
        calls.append(1)
        raise _http_error(404, {})

    with pytest.raises(GitHubError, match="HTTP 404"):
        GitHubClient(opener=opener, sleep=lambda s: None).get("/x")
    assert len(calls) == 1
