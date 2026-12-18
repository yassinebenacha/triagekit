"""Batch issue digests: a maintainer-readable summary of the triage queue."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .issues import fetch_issues, score_issue, find_duplicates
from .config import load_config
from .render import md_code_span

_SINCE = re.compile(r"^(\d+)([dh])$")


def parse_since(text: "str | None") -> "datetime | None":
    """Parse '7d' or '24h' into a cutoff datetime (UTC). None -> no cutoff."""
    if not text:
        return None
    m = _SINCE.match(text.strip())
    if not m:
        raise ValueError(f"--since must look like '7d' or '24h', got {text!r}")
    n, unit = int(m.group(1)), m.group(2)
    delta = timedelta(days=n) if unit == "d" else timedelta(hours=n)
    return datetime.now(timezone.utc) - delta


def _created(issue: dict) -> "datetime | None":
    raw = issue.get("created_at")
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def build_digest(client, repo: str, *, state: str = "open", limit: int = 200,
                 since: "str | None" = None, config: "dict | None" = None) -> str:
    cfg = config or load_config()
    cutoff = parse_since(since)
    issues = fetch_issues(client, repo, state, limit)
    if cutoff:
        issues = [i for i in issues if (_created(i) or cutoff) >= cutoff]
    dup = find_duplicates(issues, threshold=cfg["duplicate_threshold"])
    reports = []
    for i in issues:
        r = score_issue(i)
        r.duplicate_of = dup.get(i["number"])
        reports.append(r)
    reports.sort(key=lambda r: (-r.score, r.number))

    counts: dict = {}
    for r in reports:
        counts[r.classification] = counts.get(r.classification, 0) + 1

    lines = [f"## triagekit digest for {repo}", ""]
    window = f" (last {since})" if since else ""
    lines.append(f"{len(reports)} issue(s){window}: "
                 + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    lines.append("")
    actionable = [r for r in reports if r.classification == "likely-actionable"]
    needs_info = [r for r in reports if r.classification == "likely-needs-info"]
    dupes = [r for r in reports if r.duplicate_of is not None]
    if actionable:
        lines.append("### Most actionable")
        for r in actionable[:5]:
            lines.append(f"- #{r.number} ({r.score}) {md_code_span(r.title)}")
        lines.append("")
    if needs_info:
        lines.append("### Likely needs info")
        for r in needs_info[:10]:
            lines.append(f"- #{r.number} ({r.score}) {md_code_span(r.title)}")
        lines.append("")
    if dupes:
        lines.append("### Probable duplicates")
        for r in dupes[:10]:
            lines.append(f"- #{r.number} duplicates #{r.duplicate_of}: {md_code_span(r.title)}")
        lines.append("")
    if not (actionable or needs_info or dupes):
        lines.append("Nothing to triage right now.")
    lines.append("_advisory digest by triagekit - it never closes or modifies anything_")
    return "\n".join(lines)
