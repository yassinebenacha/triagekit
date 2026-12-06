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
