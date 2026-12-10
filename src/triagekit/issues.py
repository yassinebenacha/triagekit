"""Issue quality scoring and duplicate detection (no LLM required).

Quality heuristics reward what maintainers need: reproduction steps, version
info, logs and code. Dedupe uses token-overlap similarity, so it works offline
and deterministically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_WORD = re.compile(r"[a-z0-9]+")
_REPRO = re.compile(r"(steps to reproduce|reproduc|minimal (example|repro)|how to reproduce)", re.I)
_VERSION = re.compile(r"(version|^v?\d+\.\d+|python 3\.|node \d+|rustc |go1\.)", re.I | re.M)
_LOG = re.compile(r"(traceback|stack trace|error:|exception|```)", re.I)


def tokens(text: str) -> set:
    return set(_WORD.findall(text.lower()))


@dataclass
class IssueReport:
    number: int
    title: str
    score: int
    classification: str
    reasons: list[str] = field(default_factory=list)
    duplicate_of: "int | None" = None
    url: str = ""

    def to_dict(self) -> dict:
        return {
            "number": self.number, "title": self.title, "score": self.score,
            "classification": self.classification, "reasons": self.reasons,
            "duplicate_of": self.duplicate_of, "url": self.url,
        }


def score_issue(issue: dict) -> IssueReport:
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    text = f"{title}\n{body}"
    score = 30  # baseline: someone showed up
    reasons: list[str] = []

    if _REPRO.search(text):
        score += 25
        reasons.append("contains reproduction steps")
    if _VERSION.search(text):
        score += 15
        reasons.append("mentions version/environment")
    if _LOG.search(text):
        score += 15
        reasons.append("includes logs, errors or code blocks")
    if len(body) >= 400:
        score += 10
        reasons.append("substantial description")
    elif len(body) < 80:
        score -= 20
        reasons.append("very short description, likely needs info")
    assoc = (issue.get("author_association") or "").upper()
    if assoc in ("MEMBER", "OWNER", "COLLABORATOR"):
        score += 15
        reasons.append(f"author is {assoc.lower()}")
    if issue.get("comments", 0) > 5:
        score += 5
        reasons.append("active discussion")

    score = max(0, min(100, score))
    if score >= 70:
        cls = "likely-actionable"
    elif score >= 40:
        cls = "needs-review"
    else:
        cls = "likely-needs-info"
    return IssueReport(
        number=issue["number"], title=title, score=score, classification=cls,
        reasons=reasons, url=issue.get("html_url", ""),
    )


def find_duplicates(issues: list[dict], threshold: float = 0.55) -> dict:
    """Map issue number -> probable duplicate-of number.

    The closest earlier issue wins, not the first one above the threshold: a
    weak match to #3 should not beat a near-identical match to #40. Ties go to
    the older issue.
    """
    toks = {i["number"]: tokens(f"{i.get('title') or ''}\n{i.get('body') or ''}") for i in issues}
    dup: dict[int, int] = {}
    nums = sorted(toks)
    for a_i, a in enumerate(nums):
        if not toks[a]:
            continue
        best: "int | None" = None
        best_sim = 0.0
        for b in nums[:a_i]:
            if not toks[b]:
                continue
            inter = len(toks[a] & toks[b])
            union = len(toks[a] | toks[b])
            if not union:
                continue
            sim = inter / union
            if sim >= threshold and sim > best_sim:
                best, best_sim = b, sim
        if best is not None:
            dup[a] = best
    return dup


def fetch_issues(client, repo: str, state: str = "open", limit: int = 50) -> list[dict]:
    """Fetch up to `limit` issues.

    Pull requests come back from the issues endpoint and count toward the page
    size, so page until the filtered count reaches the limit; comparing the
    batch size to a hard-coded 100 stopped early and under-delivered.
    """
    out: list[dict] = []
    page = 1
    per_page = min(100, max(1, limit))
    while len(out) < limit:
        batch = client.get(f"/repos/{repo}/issues", {
            "state": state, "per_page": per_page, "page": page,
        })
        if not batch:
            break
        out.extend(i for i in batch if "pull_request" not in i)
        if len(batch) < per_page:
            break
        page += 1
    return out[:limit]


def triage_issues(client, repo: str, state: str = "open", limit: int = 50,
                  config: "dict | None" = None) -> list[IssueReport]:
    from .config import load_config

    cfg = config or load_config()
    issues = fetch_issues(client, repo, state, limit)
    dup = find_duplicates(issues, threshold=cfg["duplicate_threshold"])
    reports = []
    for i in issues:
        r = score_issue(i)
        r.duplicate_of = dup.get(i["number"])
        if r.duplicate_of is not None:
            r.reasons.append(f"probable duplicate of #{r.duplicate_of}")
        reports.append(r)
    return sorted(reports, key=lambda r: (-r.score, r.number))
