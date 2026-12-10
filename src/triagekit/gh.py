"""Minimal GitHub API client (stdlib only).

Authentication is optional: set GITHUB_TOKEN to raise rate limits.
Keys come from the environment only - never from files, flags or code.

Rate limits are handled here: the search API allows 30 requests a minute
authenticated and 10 unauthenticated, and `rep` makes several calls per author,
so a digest over a handful of authors can exhaust them. A rate-limited response
is retried after the wait GitHub asks for (Retry-After, else the gap to
X-RateLimit-Reset), up to `max_retries` times.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
MAX_WAIT = 60.0  # longest single wait we will block for before retrying


class GitHubError(RuntimeError):
    pass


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


class GitHubClient:
    def __init__(self, token: "str | None" = None, api: str = API, opener=None,
                 sleep=None, max_retries: int = 2):
        self.api = api.rstrip("/")
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep or time.sleep
        self.max_retries = max_retries

    def get(self, path: str, params: "dict | None" = None):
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
        req = urllib.request.Request(url, headers=headers)
        attempt = 0
        while True:
            try:
                with self._opener(req, timeout=30) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")[:200]
                wait = rate_limit_wait(e)
                if wait is not None and attempt < self.max_retries:
                    self._sleep(wait)
                    attempt += 1
                    continue
                hint = " (rate limited, gave up after retries)" if wait is not None else ""
                raise GitHubError(f"GET {path} -> HTTP {e.code}{hint}: {body}") from e
