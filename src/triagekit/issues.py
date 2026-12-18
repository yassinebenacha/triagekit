"""Issue quality scoring and duplicate detection (no LLM required).

Quality heuristics reward what maintainers need: reproduction steps, version
info, logs and code for a problem report; motivation and a proposal for a
feature request. Dedupe uses token-overlap similarity, so it works offline
and deterministically.

Everything is measured on what the author wrote, not on the template around
it (text.clean_body): an issue form left blank used to score "actionable"
because its own headings say "Steps to reproduce" and "Version", and issues
filed from the same form looked like duplicates of each other.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text import clean_body, without_headings

_WORD = re.compile(r"[a-z0-9]+")
_REPRO = re.compile(r"(steps to reproduce|reproduc|minimal (example|repro)|how to reproduce)", re.I)
_VERSION = re.compile(
    r"\bversions?\b"
    r"|\bv?\d+\.\d+\.\d+\b"                                   # 1.2.3, v2.0.1
    r"|\b(?:python|node(?:\.js)?|ruby|java|rustc?|go|php|npm|pip|deno|bun|dotnet)\s*v?\d+(?:\.\d+)*"
    r"|\bgo1\.\d+"
    r"|\b(?:windows|macos|ubuntu|debian|fedora|ios|android)\s*\d+",
    re.I,
)
_LOG = re.compile(r"(traceback|stack trace|\berror:|\bexception\b|```)", re.I)
_MOTIVATION = re.compile(
    r"\b(use ?case|motivation|because|so that|currently|today|problem|would help|need to|workaround)\b", re.I)
_PROPOSAL = re.compile(
    r"\b(propos\w*|suggest\w*|would like|could (?:add|support|accept|provide)|support for|an option"
    r"|a flag|instead of|alternatively)\b", re.I)
_FEATURE_LABEL = re.compile(r"enhancement|feature|proposal|idea|suggestion|\brfe\b", re.I)
_FEATURE_TITLE = re.compile(
    r"^\s*(\[(feature|enhancement|proposal|rfe|request)[^\]]*\]|feature request\b|feat(\(.*?\))?:)", re.I)

# Words that carry no topic: two issues sharing only these are not duplicates.
_STOPWORDS = frozenset("""
a an the and or but if then else when while of to in on at by for with from as into
is are was were be been being am it its this that these those there here i me my we our you
your he she they them their not no do does did done have has had can could would should will
shall may might must so too very just also only get got gets please pls thanks thank hi hello
issue bug what which who how why where after before using use used""".split())
MIN_DEDUPE_TOKENS = 4  # fewer meaningful words than this is too little text to call a duplicate
MAX_REFERENCE_REASONS = 5  # the rest stay in `references`; reasons go into a comment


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
    duplicate_similarity: "float | None" = None
    kind: str = "report"  # "report" (bug or problem) or "feature"
    references: "dict | None" = None  # reference check, see grounding.py

    def to_dict(self) -> dict:
        return {
            "number": self.number, "title": self.title, "score": self.score,
            "classification": self.classification, "kind": self.kind, "reasons": self.reasons,
            "duplicate_of": self.duplicate_of, "duplicate_similarity": self.duplicate_similarity,
            "references": self.references, "url": self.url,
        }


def issue_kind(issue: dict) -> "tuple[str, str | None]":
    """("feature", why) for a feature request, else ("report", None).

    Decided from labels (issue forms apply them at creation) or a title
    prefix such as "[Feature]" or "feat:"; nothing is guessed from prose.
    """
    for label in issue.get("labels") or []:
        name = label.get("name") if isinstance(label, dict) else label
        if isinstance(name, str) and _FEATURE_LABEL.search(name):
            return "feature", f"label '{name}'"
    if _FEATURE_TITLE.match(issue.get("title") or ""):
        return "feature", "title prefix"
    return "report", None


def _classify(score: int) -> str:
    if score >= 70:
        return "likely-actionable"
    if score >= 40:
        return "needs-review"
    return "likely-needs-info"


def score_issue(issue: dict) -> IssueReport:
    title = issue.get("title") or ""
    raw_body = issue.get("body") or ""
    body = clean_body(raw_body)
    text = f"{title}\n{body}"
    score = 30  # baseline: someone showed up
    reasons: list[str] = []
    kind, why = issue_kind(issue)

    if kind == "feature":
        reasons.append(f"treated as a feature request ({why})")
        if _MOTIVATION.search(body):
            score += 15
            reasons.append("explains the motivation or use case")
        if _PROPOSAL.search(text):
            score += 15
            reasons.append("proposes how it could work")
        if len(body) >= 200:
            score += 25
            reasons.append("describes the request in some detail")
    else:
        evidence = False
        if _REPRO.search(text):
            score += 25
            evidence = True
            reasons.append("contains reproduction steps")
        if _VERSION.search(text):
            score += 15
            evidence = True
            reasons.append("mentions version/environment")
        if _LOG.search(text):
            score += 15
            evidence = True
            reasons.append("includes logs, errors or code blocks")
        if len(body) >= 400:
            score += 10
            reasons.append("substantial description")
        if not evidence and len(body) >= 200:
            reasons.append("no reproduction steps, versions or logs found; if this is a feature "
                           "request, a label such as 'enhancement' gets it scored as one")
    if len(body) < 80:
        score -= 20
        if raw_body.strip() and len(raw_body.strip()) >= 80:
            reasons.append("very little written beyond the issue template, likely needs info")
        else:
            reasons.append("very short description, likely needs info")
    assoc = (issue.get("author_association") or "").upper()
    if assoc in ("MEMBER", "OWNER", "COLLABORATOR"):
        score += 15
        reasons.append(f"author is {assoc.lower()}")
    if issue.get("comments", 0) > 5:
        score += 5
        reasons.append("active discussion")

    score = max(0, min(100, score))
    return IssueReport(
        number=issue["number"], title=title, score=score, classification=_classify(score),
        reasons=reasons, url=issue.get("html_url", ""), kind=kind,
    )


def issue_tokens(issue: dict) -> set:
    """Topic words of an issue: title and written body, without template
    headings or stopwords. Too few words means no duplicate check at all."""
    body = without_headings(clean_body(issue.get("body") or ""))
    words = tokens(f"{issue.get('title') or ''}\n{body}") - _STOPWORDS
    return words if len(words) >= MIN_DEDUPE_TOKENS else set()


def _best_match(target: set, candidates: list, threshold: float) -> "tuple[int, float] | None":
    """Closest (number, similarity) among (number, tokens) candidates at or above
    threshold. Candidates are in ascending number order, so ties go to the older."""
    if not target:
        return None
    best: "tuple[int, float] | None" = None
    for number, toks in candidates:
        if not toks:
            continue
        sim = len(target & toks) / len(target | toks)
        if sim >= threshold and (best is None or sim > best[1]):
            best = (number, sim)
    return best


def duplicate_matches(issues: list, threshold: float = 0.55) -> dict:
    """Map issue number -> (probable duplicate-of number, similarity).

    The closest earlier issue wins, not the first one above the threshold: a
    weak match to #3 should not beat a near-identical match to #40. Ties go to
    the older issue.
    """
    toks = {i["number"]: issue_tokens(i) for i in issues}
    nums = sorted(toks)
    out: dict = {}
    for a_i, a in enumerate(nums):
        match = _best_match(toks[a], [(b, toks[b]) for b in nums[:a_i]], threshold)
        if match is not None:
            out[a] = match
    return out


def find_duplicates(issues: list, threshold: float = 0.55) -> dict:
    """Map issue number -> probable duplicate-of number."""
    return {a: m[0] for a, m in duplicate_matches(issues, threshold).items()}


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


def _mark_duplicate(report: IssueReport, match: "tuple[int, float] | None") -> None:
    if match is None:
        return
    report.duplicate_of, report.duplicate_similarity = match[0], round(match[1], 2)
    report.reasons.append(f"probable duplicate of #{match[0]} (similarity {match[1]:.2f})")


def _attach_references(report: IssueReport, issue: dict, grounder) -> None:
    """Reference findings are evidence for the maintainer, not part of the
    score: a path an issue mentions may be the reporter's own."""
    if grounder is None:
        return
    g = grounder.check(issue)
    report.references = g.to_dict()
    for f in g.findings[:MAX_REFERENCE_REASONS]:
        report.reasons.append(f"{f.detail} ({g.checked_against or 'repository'})")
    if len(g.findings) > MAX_REFERENCE_REASONS:
        report.reasons.append(f"and {len(g.findings) - MAX_REFERENCE_REASONS} more references not found "
                              "(all of them are in --json)")


def _grounder(client, repo: str, cfg: dict):
    if not cfg.get("grounding", True):
        return None
    from .grounding import IssueGrounder
    return IssueGrounder(client, repo)


def triage_issues(client, repo: str, state: str = "open", limit: int = 50,
                  config: "dict | None" = None) -> list[IssueReport]:
    from .config import load_config

    cfg = config or load_config()
    issues = fetch_issues(client, repo, state, limit)
    dup = duplicate_matches(issues, threshold=cfg["duplicate_threshold"])
    grounder = _grounder(client, repo, cfg) if issues else None
    reports = []
    for i in issues:
        r = score_issue(i)
        _mark_duplicate(r, dup.get(i["number"]))
        _attach_references(r, i, grounder)
        reports.append(r)
    return sorted(reports, key=lambda r: (-r.score, r.number))


def triage_issue(client, repo: str, number: int, config: "dict | None" = None,
                 candidates: int = 200) -> IssueReport:
    """Score one issue and compare it with up to `candidates` recent earlier issues
    (open and closed). This is what the Action runs for a new issue."""
    from .config import load_config
    from .gh import GitHubError

    cfg = config or load_config()
    issue = client.get(f"/repos/{repo}/issues/{number}")
    if not isinstance(issue, dict) or "number" not in issue:
        raise GitHubError(f"GET /repos/{repo}/issues/{number} returned no issue")
    if "pull_request" in issue:
        raise GitHubError(f"#{number} in {repo} is a pull request, not an issue")
    earlier = sorted((i for i in fetch_issues(client, repo, "all", candidates)
                      if i["number"] < number), key=lambda i: i["number"])
    report = score_issue(issue)
    _mark_duplicate(report, _best_match(issue_tokens(issue),
                                        [(i["number"], issue_tokens(i)) for i in earlier],
                                        cfg["duplicate_threshold"]))
    _attach_references(report, issue, _grounder(client, repo, cfg))
    return report
