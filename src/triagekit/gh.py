"""Minimal GitHub API client (stdlib only).

Authentication is optional: set GITHUB_TOKEN to raise rate limits.
Keys come from the environment only - never from files, flags or code.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


class GitHubClient:
    def __init__(self, token: "str | None" = None, api: str = API, opener=None):
        self.api = api.rstrip("/")
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self._opener = opener or urllib.request.urlopen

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
        try:
            with self._opener(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            raise GitHubError(f"GET {path} -> HTTP {e.code}: {e.read().decode()[:200]}") from e
