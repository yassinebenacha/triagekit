"""triagekit command line interface.

Exit codes: 0 when a report was produced (including one whose optional LLM
review failed - the report says why), 2 when the required data could not be
fetched or the arguments are wrong.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .config import load_config, load_repo_config
from .digest import build_digest
from .gh import GitHubClient, GitHubError
from .issues import triage_issues
from .pr import analyze_pr
from .rep import build_reputation
from . import comment, render, sarif


def _client(args) -> GitHubClient:
    return GitHubClient(token=getattr(args, "token", None))


def _repo(value: str) -> str:
    if not comment.valid_repo(value):
        raise argparse.ArgumentTypeError(f"expected owner/name, got {value!r}")
    return value


def _cmd_rep(args) -> int:
    if args.config:
        print("warning: rep does not use a config file; --config is ignored", file=sys.stderr)
    try:
        rep = build_reputation(_client(args), args.username)
    except GitHubError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2))
        return 0
    print("\n".join(render.rep_lines(rep)))
    return 0


def _cmd_issues(args) -> int:
    try:
        reports = triage_issues(_client(args), args.repo, state=args.state, limit=args.limit,
                                config=load_config(args.config))
    except GitHubError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2))
        return 0
    if args.sarif:
        print(sarif.dumps(sarif.issues_sarif(reports, args.repo)))
        return 0
    print("\n".join(render.issue_table_lines(reports, explain=args.explain)))
    return 0


def _cmd_pr(args) -> int:
    try:
        use_llm = True if args.llm else None
        report = analyze_pr(_client(args), args.repo, args.number, use_llm=use_llm,
                            config=load_config(args.config))
    except GitHubError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if report.llm and report.llm.get("error"):
        print(f"warning: llm review unavailable: {report.llm['error']}", file=sys.stderr)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if args.sarif:
        print(sarif.dumps(sarif.pr_sarif(report, args.repo)))
        return 0
    print("\n".join(render.pr_lines(report)))
    return 0


def _cmd_digest(args) -> int:
    try:
        out = build_digest(_client(args), args.repo, state=args.state, limit=args.limit,
                           since=args.since, config=load_config(args.config))
    except (GitHubError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(out)
    return 0


def _comment_config(args, client, repo) -> dict:
    """--config or TRIAGEKIT_CONFIG name a local file; otherwise the config is
    read from the repository's default branch, never from a PR's head."""
    if args.config or os.environ.get("TRIAGEKIT_CONFIG"):
        return load_config(args.config)
    cfg, source = load_repo_config(client, repo)
    print(f"triagekit: config from {source}" if source
          else "triagekit: no triagekit.json on the default branch, using defaults", file=sys.stderr)
    return cfg


def _cmd_comment(args) -> int:
    return comment.run(args, lambda: _client(args), _comment_config)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="triagekit",
        description="Triage tools for open-source maintainers: contributor reputation "
                    "and issue quality/dedup scoring.",
    )
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__import__('triagekit').__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("rep", help="cross-project contributor reputation")
    r.add_argument("username")
    r.add_argument("--json", action="store_true")
    # Accepted for compatibility with 0.5.x scripts; rep has no configurable policy.
    r.add_argument("--config", help=argparse.SUPPRESS)
    r.set_defaults(func=_cmd_rep)

    i = sub.add_parser("issues", help="score and dedupe open issues of a repo")
    i.add_argument("--repo", required=True, type=_repo, help="owner/name")
    i.add_argument("--state", default="open", choices=["open", "closed", "all"])
    i.add_argument("--limit", type=int, default=50)
    i.add_argument("--explain", action="store_true")
    i.add_argument("--json", action="store_true")
    i.add_argument("--sarif", action="store_true",
                   help="emit SARIF 2.1.0 for CI and code-scanning dashboards")
    i.add_argument("--config", help="path to triagekit.json")
    i.set_defaults(func=_cmd_issues)

    p = sub.add_parser("pr", help="triage a pull request (deterministic signals, optional LLM review)")
    p.add_argument("--repo", required=True, type=_repo, help="owner/name")
    p.add_argument("--number", type=int, required=True)
    p.add_argument("--llm", action="store_true",
                   help="add an advisory LLM review (needs TRIAGEKIT_LLM_API_KEY)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--sarif", action="store_true",
                   help="emit SARIF 2.1.0 for CI and code-scanning dashboards")
    p.add_argument("--config", help="path to triagekit.json")
    p.set_defaults(func=_cmd_pr)

    d = sub.add_parser("digest", help="markdown digest of the triage queue")
    d.add_argument("--repo", required=True, type=_repo, help="owner/name")
    d.add_argument("--state", default="open", choices=["open", "closed", "all"])
    d.add_argument("--limit", type=int, default=200)
    d.add_argument("--since", help="only issues created within e.g. 7d or 24h")
    d.add_argument("--config", help="path to triagekit.json")
    d.set_defaults(func=_cmd_digest)

    c = sub.add_parser("comment", help="build the Action's triage comment for a PR or issue and post it")
    c.add_argument("--event", help="webhook event JSON (default: $GITHUB_EVENT_PATH)")
    c.add_argument("--repo", type=_repo, help="owner/name (default: $GITHUB_REPOSITORY)")
    target = c.add_mutually_exclusive_group()
    target.add_argument("--pr", type=int, help="triage this pull request instead of reading an event")
    target.add_argument("--issue", type=int, help="triage this issue instead of reading an event")
    c.add_argument("--llm", action="store_true",
                   help="add the advisory LLM review to PR reports (needs TRIAGEKIT_LLM_API_KEY)")
    c.add_argument("--dry-run", action="store_true", help="print the comment, do not post it")
    c.add_argument("--quiet", action="store_true",
                   help="comment only when something is flagged (an existing comment is still updated)")
    c.add_argument("--config", help="local triagekit.json (default: the repository's, from its "
                                    "default branch)")
    c.set_defaults(func=_cmd_comment)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
