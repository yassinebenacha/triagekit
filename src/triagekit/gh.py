"""Minimal GitHub API client (stdlib only).

Authentication is optional: set GITHUB_TOKEN to raise rate limits.
Keys come from the environment only - never from files, flags or code.

The API base URL comes from GITHUB_API_URL when set (GitHub Actions sets it,
including on GitHub Enterprise Server), so a GHES token is only ever sent to
the GHES instance, never to api.github.com.

Rate limits are handled here: the search API allows 30 requests a minute
authenticated and 10 unauthenticated, and `rep` makes several calls per author,
so a digest over a handful of authors can exhaust them. A rate-limited response
is retried after the wait GitHub asks for (Retry-After, else the gap to
X-RateLimit-Reset), and a transient 502/503/504 after a short pause, up to
`max_retries` times in total.

Every failure - HTTP error, network error, timeout, malformed JSON - surfaces as
a GitHubError, so callers handle one exception type and never see a traceback.
"""
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
MAX_WAIT = 60.0  # longest single wait we will block for before retrying
TRANSIENT_WAIT = 2.0  # pause before retrying a 502/503/504
_TRANSIENT = (502, 503, 504)


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: "int | None" = None):
        super().__init__(message)
        self.status = status


def rate_limit_wait(err, max_wait: float = MAX_WAIT) -> "float | None":
    """Seconds to wait before retrying a rate-limited response, else None."""
    if err.code not in (403, 429):
        return None
    headers = err.headers or {}
    retry_after = headers.get("Retry-After")
    if retry_after:
        try:
            return min(float(retry_after), max_wait)
        except ValueError:
            pass
    remaining = headers.get("X-RateLimit-Remaining")
    reset = headers.get("X-RateLimit-Reset")
    if remaining == "0" and reset:
        try:
            return max(0.0, min(float(reset) - time.time(), max_wait))
        except ValueError:
            return None
    return max_wait if err.code == 429 else None


def default_api() -> str:
    return os.environ.get("GITHUB_API_URL") or API


class GitHubClient:
    def __init__(self, token: "str | None" = None, api: "str | None" = None, opener=None,
                 sleep=None, max_retries: int = 2):
        self.api = (api or default_api()).rstrip("/")
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep or time.sleep
        self.max_retries = max_retries

    def get(self, path: str, params: "dict | None" = None):
        return self._request("GET", path, params=params)

    def post(self, path: str, body: dict):
        return self._request("POST", path, body=body)

    def patch(self, path: str, body: dict):
        return self._request("PATCH", path, body=body)

    def _request(self, method: str, path: str, params: "dict | None" = None,
                 body: "dict | None" = None):
        url = self.api + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "triagekit",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
        except ValueError as e:
            raise GitHubError(f"invalid GitHub API URL: {self.api}") from e
        attempt = 0
        while True:
            try:
                with self._opener(req, timeout=30) as resp:
                    raw = resp.read()
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:200]
                wait = rate_limit_wait(e)
                if wait is None and e.code in _TRANSIENT:
                    wait = TRANSIENT_WAIT
                if wait is not None and attempt < self.max_retries:
                    self._sleep(wait)
                    attempt += 1
                    continue
                hint = ""
                if wait is not None:
                    hint = (" (rate limited, gave up after retries)" if e.code not in _TRANSIENT
                            else " (GitHub unavailable, gave up after retries)")
                raise GitHubError(f"{method} {path} -> HTTP {e.code}{hint}: {detail}",
                                  status=e.code) from e
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                # URLError, socket timeouts and TLS errors are all OSError subclasses;
                # HTTPException covers a connection dropped mid-response.
                reason = getattr(e, "reason", None) or str(e) or type(e).__name__
                raise GitHubError(f"{method} {path} failed: {reason}") from e
            if not raw:
                return None
            try:
                return json.loads(raw.decode())
            except (UnicodeDecodeError, ValueError) as e:
                raise GitHubError(f"{method} {path} returned a response that is not JSON") from e
