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
