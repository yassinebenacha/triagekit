"""triagekit command line interface."""
from __future__ import annotations

import argparse
import json
import sys

from .config import load_config
from .digest import build_digest
from .gh import GitHubClient, GitHubError
from .issues import triage_issues
from .pr import analyze_pr
from .rep import build_reputation
from . import sarif


def _client(args) -> GitHubClient:
    return GitHubClient(token=getattr(args, "token", None))


def _cmd_rep(args) -> int:
    try:
        rep = build_reputation(_client(args), args.username)
    except GitHubError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2))
        return 0
    d = rep.to_dict()
    print(f"{d['username']}: {d['classification']}")
    if rep.total_prs:
        print(f"  PRs: {d['merged_prs']}/{d['total_prs']} merged ({d['merge_rate']:.0%}), "
              f"{d['repos_touched_last_100_prs']} repos in last 100 PRs, "
              f"{d['recent_prs_90d']} PRs in last 90 days")
    print(f"  account: {d['account_age_days']} days old, {d['public_repos']} public repos, "
          f"{d['followers']} followers")
    for r in d["reasons"]:
        print(f"  - {r}")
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
    print(f"{'score':>5}  {'#':>6}  {'class':<19} title")
    for r in reports:
        dup = f" (dup of #{r.duplicate_of})" if r.duplicate_of else ""
        print(f"{r.score:>5}  {r.number:>6}  {r.classification:<19} {r.title[:70]}{dup}")
        if args.explain:
            for reason in r.reasons:
                print(f"{'':>16}- {reason}")
    return 0


def _cmd_pr(args) -> int:
    try:
        use_llm = True if args.llm else None
        report = analyze_pr(_client(args), args.repo, args.number, use_llm=use_llm,
                            config=load_config(args.config))
    except GitHubError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if args.sarif:
        print(sarif.dumps(sarif.pr_sarif(report, args.repo)))
        return 0
    print(f"PR #{report.number}: {report.title} (by {report.author})")
    print(f"  +{report.additions}/-{report.deletions} across {report.files_changed} files"
          + (f", linked issues: {report.linked_issues}" if report.linked_issues else ""))
    if report.flags:
        print("  flags:")
        for f in report.flags:
            print(f"    - {f}")
    else:
        print("  flags: none")
    if report.llm:
        llm = report.llm
        print(f"  llm review ({llm.get('model','?')}): {llm['verdict']}")
        if llm.get("summary"):
            print(f"    {llm['summary']}")
        for p in llm.get("problems", []):
            print(f"    - {p}")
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
    r.add_argument("--config", help="path to triagekit.json (default: ./triagekit.json or .github/triagekit.json)")
    r.set_defaults(func=_cmd_rep)

    i = sub.add_parser("issues", help="score and dedupe open issues of a repo")
    i.add_argument("--repo", required=True, help="owner/name")
    i.add_argument("--state", default="open", choices=["open", "closed", "all"])
    i.add_argument("--limit", type=int, default=50)
    i.add_argument("--explain", action="store_true")
    i.add_argument("--json", action="store_true")
    i.add_argument("--sarif", action="store_true",
                   help="emit SARIF 2.1.0 for CI and code-scanning dashboards")
    i.add_argument("--config", help="path to triagekit.json")
    i.set_defaults(func=_cmd_issues)

    p = sub.add_parser("pr", help="triage a pull request (deterministic signals, optional LLM review)")
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--number", type=int, required=True)
    p.add_argument("--llm", action="store_true",
                   help="add an advisory LLM review (needs TRIAGEKIT_LLM_API_KEY)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--sarif", action="store_true",
                   help="emit SARIF 2.1.0 for CI and code-scanning dashboards")
    p.add_argument("--config", help="path to triagekit.json")
    p.set_defaults(func=_cmd_pr)

    d = sub.add_parser("digest", help="markdown digest of the triage queue")
    d.add_argument("--repo", required=True, help="owner/name")
    d.add_argument("--state", default="open", choices=["open", "closed", "all"])
    d.add_argument("--limit", type=int, default=200)
    d.add_argument("--since", help="only issues created within e.g. 7d or 24h")
    d.add_argument("--config", help="path to triagekit.json")
    d.set_defaults(func=_cmd_digest)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
