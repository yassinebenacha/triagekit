"""Pull-request triage: deterministic signals plus an optional LLM review.

Deterministic signals cost nothing and catch the common slop patterns (empty
description, giant diff, no tests, generic title, no linked issue). The LLM
review is opt-in, advisory only, and never triggers any action by itself.

The description is judged on what the author wrote: a PR template left as it
is (headings, HTML-comment instructions, an unticked checklist) counts as
boilerplate, and a `Fixes #123` example inside a template comment is not a link.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text import clean_body, strip_comments

# GitHub's closing keywords, then #N, owner/repo#N or an issue URL on any host.
_LINKED = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
    r"(?:#(?P<num>\d+)\b"
    r"|(?P<repo>[\w.-]+/[\w.-]+)#(?P<rnum>\d+)\b"
    r"|https?://[\w.-]+/(?P<urepo>[\w.-]+/[\w.-]+)/issues/(?P<unum>\d+)\b)",
    re.I,
)
# Extensions of files that are source code, where a change usually wants a test.
# Docs, config, lockfiles, workflows and data are deliberately not in the list.
CODE_EXTENSIONS = frozenset("""
py pyx pyi js jsx mjs cjs ts tsx mts cts go rs java kt kts scala groovy c h cc cpp cxx hpp hh
cs fs vb rb php swift m mm dart lua ex exs erl hrl hs ml mli clj cljs r jl vue svelte zig nim
sol pl pm elm cr""".split())
_GENERIC_TITLE = re.compile(r"^(update|fix|changes?|improve|misc|patch|wip)[\s.]*$", re.I)


@dataclass
class PRReport:
    number: int
    title: str
    author: str
    additions: int = 0
    deletions: int = 0
    files_changed: int = 0
    linked_issues: list = field(default_factory=list)   # issues in this repository
    external_links: list = field(default_factory=list)  # "owner/repo#N" elsewhere
    flags: list = field(default_factory=list)
    llm: "dict | None" = None
    url: str = ""
    files: list = field(default_factory=list)   # changed paths, for SARIF anchors
    author_type: str = "User"                    # "Bot" for app and bot accounts
    grounding: "dict | None" = None              # reference check, see grounding.py

    def to_dict(self) -> dict:
        return {
            "number": self.number, "title": self.title, "author": self.author,
            "additions": self.additions, "deletions": self.deletions,
            "files_changed": self.files_changed, "linked_issues": self.linked_issues,
            "external_links": self.external_links,
            "flags": self.flags, "llm": self.llm, "url": self.url,
            "files": self.files, "author_type": self.author_type,
            "grounding": self.grounding,
        }


def parse_links(body: str, repo: str) -> "tuple[list, list]":
    """(issue numbers in this repo, ["owner/repo#N" elsewhere]) the PR says it closes.

    HTML comments are ignored, so a template's `<!-- Fixes #123 -->` example
    is not a link.
    """
    same, other = set(), set()
    for m in _LINKED.finditer(strip_comments(body)):
        target_repo = m.group("repo") or m.group("urepo")
        num = int(m.group("num") or m.group("rnum") or m.group("unum"))
        if target_repo is None or target_repo.lower() == repo.lower():
            same.add(num)
        else:
            other.add(f"{target_repo}#{num}")
    return sorted(same), sorted(other)


def is_code_file(name: str) -> bool:
    base = name.rsplit("/", 1)[-1].lower()
    return "." in base and base.rsplit(".", 1)[1] in CODE_EXTENSIONS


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

    linked, external = parse_links(body, repo)
    report = PRReport(
        number=number, title=title, author=(pr.get("user") or {}).get("login", "?"),
        author_type=(pr.get("user") or {}).get("type") or "User",
        additions=pr.get("additions", 0), deletions=pr.get("deletions", 0),
        files_changed=pr.get("changed_files", len(files)),
        linked_issues=linked, external_links=external,
        url=pr.get("html_url", ""),
        files=[f.get("filename", "") for f in files if f.get("filename")],
    )

    written = clean_body(body)
    if flags_on["empty_description"] and len(written) < cfg["min_body_length"]:
        if body.strip() and len(body.strip()) >= cfg["min_body_length"]:
            report.flags.append("empty or boilerplate description: only template text "
                                "(headings, comments, checklists) was left")
        else:
            report.flags.append("empty or boilerplate description")
    if flags_on.get("empty_diff", True) and not files and report.additions + report.deletions == 0:
        report.flags.append("changes no files: the PR has an empty diff")
    if flags_on["generic_title"] and _GENERIC_TITLE.match(title.strip()):
        report.flags.append("generic title says nothing about the change")
    if flags_on["large_diff"] and report.additions + report.deletions > cfg["large_diff_threshold"]:
        report.flags.append(f"very large diff (+{report.additions}/-{report.deletions}): costly to review")
    if flags_on["no_linked_issue"] and not (report.linked_issues or report.external_links):
        report.flags.append("no linked issue (no 'fixes #N')")

    names = [f.get("filename", "") for f in files]
    test_files = [n for n in names if _is_test_file(n)]
    code_files = [n for n in names if is_code_file(n) and not _is_test_file(n)]
    if flags_on["no_tests"] and code_files and not test_files:
        report.flags.append("changes code but no test files")

    fetched: dict = {}
    if cfg.get("grounding", True):
        from .grounding import ground_pr

        g, fetched = ground_pr(client, repo, pr, files, body, report.linked_issues)
        report.grounding = g.to_dict()
        refs = [f.ref for f in g.of_kind("missing_path", "unresolved_import")]
        if refs:
            more = f" (+{len(refs) - 3} more)" if len(refs) > 3 else ""
            report.flags.append(f"references not found in the repository: {', '.join(refs[:3])}{more}")
        for f in g.of_kind("linked_issue"):
            report.flags.append(f"linked issue problem: {f.detail}")

    if use_llm:
        report.llm = _llm_review(client, repo, report, title, body, files, cfg["llm"]["model"], fetched)
    return report


def _llm_review(client, repo: str, report: PRReport, title: str, body: str, files: list,
                model: "str | None", fetched: "dict | None" = None) -> dict:
    """The optional review. A failure is recorded in the result, never raised:
    the deterministic signals above stay valid whatever happens here."""
    from .gh import GitHubError
    from .llm import LLMError, review_pr

    issue_context = ""
    if report.linked_issues:
        n = report.linked_issues[0]
        try:
            issue = (fetched or {}).get(n) or client.get(f"/repos/{repo}/issues/{n}") or {}
            issue_context = f"Issue #{n}: {issue.get('title') or ''}\n{(issue.get('body') or '')[:3000]}"
        except GitHubError as exc:
            issue_context = f"(the PR links #{n}, but it could not be fetched: {exc})"
    try:
        return review_pr(
            pr_title=title, pr_body=body[:3000],
            issue_context=issue_context, diff=diff_excerpt(files),
            model=model, files=files, facts=verified_facts(report),
        )
    except LLMError as exc:
        return {"error": str(exc)}


def verified_facts(report: PRReport) -> list:
    """What triagekit established itself, given to the model as reliable context."""
    facts = [f"the PR changes {report.files_changed} files (+{report.additions}/-{report.deletions})"]
    facts.extend(f"deterministic check: {flag}" for flag in report.flags)
    if not report.flags:
        facts.append("deterministic checks: none raised a flag")
    g = report.grounding or {}
    if g:
        facts.append(f"reference check: {g.get('checked', 0)} references (paths, local imports, "
                     f"linked issues) checked against {g.get('checked_against')}, "
                     f"{len(g.get('findings') or [])} not found")
        facts.extend(f"reference check: {f['source']}: {f['detail']}" for f in g.get("findings") or [])
        facts.extend(f"reference check incomplete: {x}" for x in g.get("limitations") or [])
    return facts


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
