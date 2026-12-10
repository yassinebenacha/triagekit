"""Pull-request triage: deterministic signals plus an optional LLM review.

Deterministic signals cost nothing and catch the common slop patterns (empty
description, giant diff, no tests, generic title, no linked issue). The LLM
review is opt-in, advisory only, and never triggers any action by itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_LINKED = re.compile(r"(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\s+#(\d+)", re.I)
_GENERIC_TITLE = re.compile(r"^(update|fix|changes?|improve|misc|patch|wip)[\s.]*$", re.I)


@dataclass
class PRReport:
    number: int
    title: str
    author: str
    additions: int = 0
    deletions: int = 0
    files_changed: int = 0
    linked_issues: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    llm: "dict | None" = None
    url: str = ""
    files: list = field(default_factory=list)   # changed paths, for SARIF anchors

    def to_dict(self) -> dict:
        return {
            "number": self.number, "title": self.title, "author": self.author,
            "additions": self.additions, "deletions": self.deletions,
            "files_changed": self.files_changed, "linked_issues": self.linked_issues,
            "flags": self.flags, "llm": self.llm, "url": self.url,
            "files": self.files,
        }


def diff_excerpt(files: list, max_chars: int = 12000) -> str:
    parts = []
    for f in files:
        patch = f.get("patch") or ""
        if patch:
            parts.append(f"--- {f.get('filename', '?')} ({f.get('status', '?')})\n{patch}")
    out = "\n".join(parts)
    return out[:max_chars]


def _fetch_all_files(client, repo: str, number: int, cap: int = 300) -> list:
    files: list = []
    page = 1
    while len(files) < cap:
        batch = client.get(f"/repos/{repo}/pulls/{number}/files", {"per_page": 100, "page": page})
        if not batch:
            break
        files.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return files[:cap]


def analyze_pr(client, repo: str, number: int, *, use_llm: "bool | None" = None,
               config: "dict | None" = None) -> PRReport:
    from .config import load_config

    cfg = config or load_config()
    if use_llm is None:
        use_llm = bool(cfg["llm"]["enabled"])
    flags_on = cfg["flags"]

    pr = client.get(f"/repos/{repo}/pulls/{number}")
    files = _fetch_all_files(client, repo, number)
    body = pr.get("body") or ""
    title = pr.get("title") or ""

    report = PRReport(
        number=number, title=title, author=(pr.get("user") or {}).get("login", "?"),
        additions=pr.get("additions", 0), deletions=pr.get("deletions", 0),
        files_changed=pr.get("changed_files", len(files)),
        linked_issues=sorted({int(n) for n in _LINKED.findall(body)}),
        url=pr.get("html_url", ""),
        files=[f.get("filename", "") for f in files if f.get("filename")],
    )

    if flags_on["empty_description"] and len(body.strip()) < cfg["min_body_length"]:
        report.flags.append("empty or boilerplate description")
    if flags_on["generic_title"] and _GENERIC_TITLE.match(title.strip()):
        report.flags.append("generic title says nothing about the change")
    if flags_on["large_diff"] and report.additions + report.deletions > cfg["large_diff_threshold"]:
        report.flags.append(f"very large diff (+{report.additions}/-{report.deletions}): costly to review")
    if flags_on["no_linked_issue"] and not report.linked_issues:
        report.flags.append("no linked issue (no 'fixes #N')")

    names = [f.get("filename", "") for f in files]
    code_files = [n for n in names if not _is_test_file(n)]
    test_files = [n for n in names if _is_test_file(n)]
    if flags_on["no_tests"] and code_files and not test_files:
        report.flags.append("changes code but no test files")

    if use_llm:
        from .llm import review_pr

        issue_context = ""
        if report.linked_issues:
            issue = client.get(f"/repos/{repo}/issues/{report.linked_issues[0]}")
            issue_context = f"Issue #{issue['number']}: {issue.get('title','')}\n{(issue.get('body') or '')[:3000]}"
        report.llm = review_pr(
            pr_title=title, pr_body=body[:3000],
            issue_context=issue_context, diff=diff_excerpt(files),
            model=cfg["llm"]["model"],
        )
    return report


def _is_test_file(name: str) -> bool:
    """Match test files by path and naming convention, not substrings.

    True for tests/ directories, test_*.py, *_test.py, *.test.js and friends;
    False for latest_contest.py or attestation.py.
    """
    parts = name.lower().split("/")
    base = parts[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return (
        any(p in ("test", "tests", "__tests__") for p in parts[:-1])
        or stem.startswith("test_")
        or stem.endswith("_test")
        or stem.endswith(".test")
        or stem.endswith(".spec")
        or base == "conftest.py"
    )
