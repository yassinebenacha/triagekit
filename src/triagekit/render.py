"""Plain-text rendering of reports, shared by the CLI and the Action comment.

Any field that came from someone else (titles, model output, paths quoted from
a PR) goes through text.one_line, so a rendered line can never break out of the
code block it is posted in.
"""
from __future__ import annotations

import re

from .text import one_line

_BACKTICKS = re.compile(r"`+")
MAX_FINDINGS_SHOWN = 10  # the rest are in --json; a comment has a size limit


def fence_block(lines: list, info: str = "text") -> str:
    """A Markdown code block that its content cannot close.

    The fence is one backtick longer than the longest backtick run inside, so
    even a line of backticks in the content is just text (CommonMark closes a
    block only with a fence at least as long as the opening one). Inside a code
    block GitHub renders no links, images or @mentions.
    """
    content = "\n".join(lines)
    longest = max((len(m) for m in _BACKTICKS.findall(content)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{info}\n{content}\n{fence}"


def md_code_span(text, max_len: int = 120) -> str:
    """Untrusted text as an inline Markdown code span: no links, images,
    HTML or @mentions are rendered inside it, whatever it contains."""
    s = one_line(text, max_len)
    longest = max((len(m) for m in _BACKTICKS.findall(s)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if s.startswith("`") or s.endswith("`") or not s else ""
    return f"{ticks}{pad}{s}{pad}{ticks}"


def issue_lines(report) -> list:
    lines = [f"#{report.number} score {report.score}/100 ({report.classification})"]
    lines.extend(f"- {one_line(reason)}" for reason in report.reasons)
    refs = getattr(report, "references", None) or {}
    lines.extend(f"- reference check incomplete: {one_line(x)}" for x in refs.get("limitations", []))
    return lines


def grounding_lines(g: "dict | None", indent: str = "  ") -> list:
    if not g:
        return []
    lines = []
    where = one_line(g.get("checked_against") or "the repository", 120)
    findings = g.get("findings") or []
    if findings:
        lines.append(f"{indent}references not found (checked against {where}):")
        lines.extend(f"{indent}  - {one_line(f['source'] + ': ' + f['detail'])}"
                     for f in findings[:MAX_FINDINGS_SHOWN])
        if len(findings) > MAX_FINDINGS_SHOWN:
            lines.append(f"{indent}  - and {len(findings) - MAX_FINDINGS_SHOWN} more (all of them are in --json)")
    elif g.get("checked"):
        lines.append(f"{indent}references: {g['checked']} checked against {where}, none missing")
    lines.extend(f"{indent}reference check incomplete: {one_line(x)}" for x in g.get("limitations") or [])
    return lines


def rep_lines(rep) -> list:
    d = rep.to_dict()
    lines = [f"{one_line(d['username'], 60)}: {d['classification']}"]
    bot = d.get("account_type") == "Bot"
    if rep.total_prs and not bot:
        lines.append(f"  PRs in repositories they do not own: {d['merged_prs']} merged, "
                     f"{d['closed_unmerged_prs']} closed without merge, {d['open_prs']} open")
        lines.append(f"  {d['repos_touched_last_100_prs']} repositories in the last {d['sample_size']} PRs, "
                     f"{d['recent_prs_90d']} PRs in the last 90 days, "
                     f"{d['avg_comments_last_100_prs']} comments per PR on average")
    lines.append(f"  account: {d['account_age_days']} days old, {d['public_repos']} public repos, "
                 f"{d['followers']} followers")
    lines.extend(f"  - {one_line(r)}" for r in d["reasons"])
    if not bot:
        lines.append("  (past outcomes in other repositories, not a judgment of this PR or its author)")
    return lines


def llm_lines(llm: "dict | None", indent: str = "  ") -> list:
    if not llm:
        return []
    if llm.get("error"):
        return [f"{indent}llm review unavailable: {one_line(llm['error'], 300)}"]
    lines = [f"{indent}llm review, unverified model opinion ({one_line(llm.get('model') or '?', 80)}): "
             f"{llm.get('verdict', 'unclear')}"]
    if llm.get("summary"):
        lines.append(f"{indent}  {one_line(llm['summary'], 500)}")
    lines.extend(f"{indent}  - {one_line(problem_text(p))}" for p in llm.get("problems", []))
    dropped = llm.get("dropped") or 0
    if dropped:
        lines.append(f"{indent}  ({dropped} more {'claim' if dropped == 1 else 'claims'} dropped: "
                     "not tied to a file this PR changes, quoting text that is not in it, or malformed)")
    return lines


def problem_text(problem) -> str:
    """'file: issue (quote: "...")' for a checked model problem; strings pass through."""
    if not isinstance(problem, dict):
        return str(problem)
    text = f"{problem.get('file', '?')}: {problem.get('issue', '')}"
    if problem.get("evidence"):
        text += f' (quote: "{problem["evidence"]}")'
    return text


def pr_lines(report) -> list:
    lines = [f"PR #{report.number}: {one_line(report.title, 200)} (by {one_line(report.author, 60)})"]
    links = [f"#{n}" for n in report.linked_issues] + list(getattr(report, "external_links", []))
    lines.append(f"  +{report.additions}/-{report.deletions} across {report.files_changed} files"
                 + (f", links: {', '.join(one_line(x, 80) for x in links)}" if links else ""))
    if report.flags:
        lines.append("  flags:")
        lines.extend(f"    - {one_line(f)}" for f in report.flags)
    else:
        lines.append("  flags: none")
    lines.extend(grounding_lines(getattr(report, "grounding", None)))
    lines.extend(llm_lines(report.llm))
    return lines


def issue_table_lines(reports, explain: bool = False) -> list:
    lines = [f"{'score':>5}  {'#':>6}  {'class':<19} title"]
    for r in reports:
        dup = f" (dup of #{r.duplicate_of})" if r.duplicate_of else ""
        lines.append(f"{r.score:>5}  {r.number:>6}  {r.classification:<19} {one_line(r.title, 70)}{dup}")
        if explain:
            lines.extend(f"{'':>16}- {one_line(reason)}" for reason in r.reasons)
    return lines
