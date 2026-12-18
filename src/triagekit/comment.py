"""The GitHub Action's work: build one triage comment for a PR or issue, post it.

This used to be shell and jq inside action.yml, with no tests. It is Python now
so every path is tested, and so a failure stays local:

- Each section (reputation, PR signals, issue quality) is computed on its own.
  One that fails is posted as "unavailable: <reason>" next to the ones that
  worked, instead of aborting the whole step or posting an empty report.
- Untrusted text is rendered inside code blocks whose fence is longer than any
  backtick run in the content, so nothing can break out of them.
- The comment is updated in place: an existing triagekit comment is found by
  its marker at the very start of the body, written by a bot account (or by the
  token's own user), across every page of comments.
- When the report is echoed to the Actions log, workflow commands are switched
  off around it, so text from a PR cannot be read as a `::command::`.
- The report is always added to the job summary. With --quiet, a comment is
  posted only when a section flagged something; an existing comment is still
  updated, so a warning that no longer applies does not stay up.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from . import render
from .gh import GitHubError
from .text import one_line

MARKER = "<!-- triagekit -->"
REPORTS_URL = "https://github.com/yassinebenacha/triagekit/blob/main/docs/REPORTS.md"
FOOTER = (f"_advisory only - triagekit never closes or modifies anything. "
          f"[How to read this report, and its known false positives]({REPORTS_URL})_")
MAX_COMMENT_PAGES = 30  # 3000 comments; a thread longer than that gets a new comment
MAX_COMMENT_CHARS = 60000  # GitHub rejects a comment body over 65536 characters
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def valid_repo(repo) -> bool:
    return isinstance(repo, str) and bool(_REPO.match(repo)) and ".." not in repo


@dataclass
class Target:
    repo: str
    number: int
    kind: str  # "pr" or "issue"
    author: "str | None" = None
    author_type: "str | None" = None


@dataclass
class Section:
    title: str
    lines: list = field(default_factory=list)
    error: "str | None" = None
    signal: bool = False  # something worth a maintainer's attention, for --quiet


def pr_signal(report) -> bool:
    llm = report.llm or {}
    return bool(report.flags) or bool(llm.get("problems")) or llm.get("verdict") == "likely-unrelated"


def rep_signal(rep) -> bool:
    from .rep import HIGH_RECENT_VOLUME, MOSTLY_UNMERGED

    return rep.classification in (MOSTLY_UNMERGED, HIGH_RECENT_VOLUME)


def issue_signal(report) -> bool:
    refs = report.references or {}
    return (report.classification == "likely-needs-info" or report.duplicate_of is not None
            or bool(refs.get("findings")))


def target_from_event(event: dict, repo: str) -> "Target | None":
    """The PR or issue a webhook event is about, or None when there is none."""
    pr = event.get("pull_request")
    if isinstance(pr, dict) and pr.get("number") is not None:
        user = pr.get("user") or {}
        return Target(repo, int(pr["number"]), "pr", user.get("login"), user.get("type"))
    issue = event.get("issue")
    if isinstance(issue, dict) and issue.get("number") is not None:
        user = issue.get("user") or {}
        kind = "pr" if "pull_request" in issue else "issue"
        return Target(repo, int(issue["number"]), kind, user.get("login"), user.get("type"))
    return None


def _guard(section: Section, compute) -> Section:
    """Run one section; record a failure in it instead of raising."""
    try:
        section.lines = compute()
    except GitHubError as exc:
        section.error = one_line(str(exc), 300)
    except Exception as exc:  # a bug in one section must not take the others down
        with _commands_off(sys.stderr):  # the traceback may quote data from the PR
            traceback.print_exc(file=sys.stderr)
        section.error = f"internal error ({type(exc).__name__}); please report it with the job log"
    return section


def _reputation_section(client, author: "str | None", author_type: "str | None") -> Section:
    from .rep import build_reputation

    section = Section("Contributor reputation")
    if not author or author == "?":
        section.error = "the PR author could not be determined"
        return section
    if author_type == "Bot":
        section.lines = [f"{one_line(author, 60)}: automated account, reputation not computed"]
        return section

    def compute():
        rep = build_reputation(client, author)
        section.signal = rep_signal(rep)
        return render.rep_lines(rep)

    return _guard(section, compute)


def _pr_sections(client, target: Target, use_llm: bool, config: dict) -> list:
    from .pr import analyze_pr

    found = {}

    def compute():
        report = analyze_pr(client, target.repo, target.number,
                            use_llm=True if use_llm else None, config=config)
        found["report"] = report
        return render.pr_lines(report)

    pr_section = _guard(Section("PR signals"), compute)
    report = found.get("report")
    pr_section.signal = report is not None and pr_signal(report)
    author = report.author if report else target.author
    author_type = report.author_type if report else target.author_type
    return [_reputation_section(client, author, author_type), pr_section]


def _issue_sections(client, target: Target, config: dict) -> list:
    from .issues import triage_issue

    section = Section("Issue quality")

    def compute():
        report = triage_issue(client, target.repo, target.number, config=config)
        section.signal = issue_signal(report)
        return render.issue_lines(report)

    return [_guard(section, compute)]


def build_sections(client, target: Target, *, use_llm: bool, config: dict) -> list:
    if target.kind == "pr":
        return _pr_sections(client, target, use_llm, config)
    return _issue_sections(client, target, config)


def _section_lines(section: Section) -> list:
    return section.lines if section.error is None else [f"unavailable: {section.error}"]


def render_comment(sections: list, max_chars: "int | None" = MAX_COMMENT_CHARS) -> str:
    """The comment body. Past max_chars, each section keeps its first lines and
    says how many it left out, so GitHub never refuses the comment for its size."""
    blocks = [_section_lines(s) for s in sections]
    if max_chars is not None and sum(len(line) + 1 for lines in blocks for line in lines) > max_chars - 2000:
        budget = (max_chars - 2000) // max(1, len(blocks))
        trimmed = []
        for lines in blocks:
            kept: list = []
            used = 0
            for line in lines:
                if used + len(line) + 1 > budget - 120:
                    kept.append(f"... {len(lines) - len(kept)} more lines not shown: the comment would exceed "
                                "GitHub's size limit (the job log has them all)")
                    break
                kept.append(line)
                used += len(line) + 1
            trimmed.append(kept)
        blocks = trimmed
    parts = [MARKER, "### triagekit report", ""]
    for section, lines in zip(sections, blocks):
        parts.append(f"**{section.title}**")
        parts.append(render.fence_block(lines))
    parts.append(FOOTER)
    return "\n".join(parts) + "\n"


def _own_login(client) -> "str | None":
    try:
        return (client.get("/user") or {}).get("login")
    except GitHubError:
        return None  # GITHUB_TOKEN cannot read /user; its comments are matched as a Bot


def find_existing_comment(client, repo: str, number: int) -> "int | None":
    """Id of the triagekit comment to update, or None.

    Only a comment that starts with the marker counts, and only when a bot
    account wrote it (github-actions[bot] or an app) or the token's own user
    did: a marker pasted by anyone else is ignored.
    """
    by_users = []
    for page in range(1, MAX_COMMENT_PAGES + 1):
        batch = client.get(f"/repos/{repo}/issues/{number}/comments",
                           {"per_page": 100, "page": page}) or []
        for c in batch:
            if not (c.get("body") or "").startswith(MARKER):
                continue
            user = c.get("user") or {}
            if user.get("type") == "Bot":
                return c.get("id")
            by_users.append((user.get("login"), c.get("id")))
        if len(batch) < 100:
            break
    if by_users:
        me = _own_login(client)
        for login, cid in by_users:
            if me and login == me:
                return cid
    return None


def post_comment(client, repo: str, number: int, body: str,
                 create: bool = True) -> "tuple[str, int | None]":
    """Update the triagekit comment, or create one ("skipped" when create is False)."""
    existing = find_existing_comment(client, repo, number)
    if existing is not None:
        client.patch(f"/repos/{repo}/issues/comments/{existing}", {"body": body})
        return "updated", existing
    if not create:
        return "skipped", None
    created = client.post(f"/repos/{repo}/issues/{number}/comments", {"body": body}) or {}
    return "created", created.get("id")


def write_summary(body: str, outcome: str) -> None:
    """Append the report and what happened to the comment to the job summary."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    text = body[len(MARKER) + 1:] if body.startswith(MARKER + "\n") else body
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{text}\n_{outcome}_\n\n")
    except OSError as exc:
        print(f"warning: could not write the job summary: {exc}", file=sys.stderr)


def _in_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


@contextlib.contextmanager
def _commands_off(out):
    """In Actions, make the runner ignore workflow commands in what is printed inside."""
    if not _in_actions():
        yield
        return
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}", file=out, flush=True)
    try:
        yield
    finally:
        print(f"::{token}::", file=out, flush=True)


def print_report(body: str, out=None) -> None:
    out = out or sys.stdout
    with _commands_off(out):
        print(body, file=out)


def _post_hint(exc: GitHubError) -> str:
    if exc.status in (403, 404):
        return (" - the token cannot write comments here. The workflow needs"
                " `issues: write` and `pull-requests: write`; on `pull_request` events from"
                " forks the token is read-only, so use `pull_request_target` or set comment: false")
    return ""


def _load_target(args) -> "tuple[Target | None, str | None]":
    """(target, error). (None, None) means the event has nothing to triage."""
    repo = args.repo or os.environ.get("GITHUB_REPOSITORY")
    if args.pr or args.issue:
        if not isinstance(repo, str) or not valid_repo(repo):
            return None, "a repository (--repo owner/name or GITHUB_REPOSITORY) is required"
        return Target(repo, args.pr or args.issue, "pr" if args.pr else "issue"), None
    path = args.event or os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return None, "give --event PATH, --pr N or --issue N (GITHUB_EVENT_PATH is not set)"
    try:
        event = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"could not read the event file {path}: {exc}"
    if not isinstance(event, dict):
        return None, f"the event file {path} does not contain a JSON object"
    repo = repo or (event.get("repository") or {}).get("full_name")
    if not isinstance(repo, str) or not valid_repo(repo):
        return None, "could not determine the repository (owner/name)"
    try:
        return target_from_event(event, repo), None
    except (TypeError, ValueError):
        return None, "the event's pull request or issue number is not a number"


def run(args, client_factory, config_loader) -> int:
    target, error = _load_target(args)
    if error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if target is None:
        print("triagekit: no pull request or issue in this event, nothing to do")
        return 0

    client = client_factory()
    config = config_loader(args, client, target.repo)
    sections = build_sections(client, target, use_llm=args.llm, config=config)
    body = render_comment(sections)
    full = render_comment(sections, max_chars=None)
    print_report(full)
    for section in sections:
        if section.error is not None:
            print(f"warning: {section.title} unavailable: {section.error}", file=sys.stderr)
            if _in_actions():
                print(f"::warning title=triagekit::{section.title} unavailable, see the job log")

    if args.dry_run:
        print("triagekit: dry run, comment not posted", file=sys.stderr)
        write_summary(full, "comment not posted (dry run / comment: false)")
        return 0
    quiet_skip = getattr(args, "quiet", False) and not any(s.signal for s in sections)
    try:
        action, _ = post_comment(client, target.repo, target.number, body, create=not quiet_skip)
    except GitHubError as exc:
        print(f"error: could not post the comment: {one_line(str(exc), 300)}{_post_hint(exc)}", file=sys.stderr)
        write_summary(full, f"comment could not be posted: {render.md_code_span(str(exc), 200)}")
        return 2
    if action == "skipped":
        print("triagekit: quiet mode and nothing flagged, no comment posted", file=sys.stderr)
        write_summary(full, "no comment posted: quiet mode and nothing flagged")
        return 0
    print(f"triagekit: {action} comment on #{target.number}", file=sys.stderr)
    write_summary(full, f"comment {action} on #{target.number}")
    return 0
