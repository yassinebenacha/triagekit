"""Test doubles for the GitHub API and the LLM endpoint. No network is used."""
from __future__ import annotations

import copy
import io
import json
import urllib.error

from triagekit.gh import GitHubError


class FakeResp:
    def __init__(self, payload=None, raw: "bytes | None" = None):
        self.payload = payload
        self.raw = raw

    def read(self):
        if self.raw is not None:
            return self.raw
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code: int, body: bytes = b"", headers=None, url: str = "https://example.test/x"):
    return urllib.error.HTTPError(url, code, "err", headers or {}, io.BytesIO(body))


def llm_opener(content=None, *, exc=None, payload=None):
    """An opener for llm.review_pr that returns `content` as the model reply."""
    calls = []

    def opener(req, timeout=0):
        calls.append(req)
        if exc is not None:
            raise exc
        if payload is not None:
            return FakeResp(payload)
        return FakeResp({"choices": [{"message": {"content": content}}]})

    opener.calls = calls
    return opener


class FakeGitHub:
    """A GitHub client answering from a route table.

    routes maps (METHOD, path) to a response, an exception to raise, or a
    callable (params, body) -> response. Unknown routes answer 404, like the API.
    Every call is recorded in .calls as (method, path, params, body).
    """

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def _dispatch(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        if (method, path) not in self.routes:
            raise GitHubError(f"{method} {path} -> HTTP 404: Not Found", status=404)
        result = self.routes[(method, path)]
        if callable(result):
            result = result(params, body)
        if isinstance(result, Exception):
            raise result
        return copy.deepcopy(result)

    def get(self, path, params=None):
        return self._dispatch("GET", path, params)

    def post(self, path, body=None):
        return self._dispatch("POST", path, None, body)

    def patch(self, path, body=None):
        return self._dispatch("PATCH", path, None, body)

    def paths(self, method=None):
        return [c[1] for c in self.calls if method is None or c[0] == method]
