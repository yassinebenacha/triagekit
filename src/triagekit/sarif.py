"""SARIF 2.1.0 output, so triage results can ride along in CI.

Where a result points matters to the consumer:

- A PR result is anchored at a changed file in the repository (line 1), which
  is what GitHub code scanning needs to display an alert. The PR URL stays in
  `properties`.
- An issue is not a file, so an issue result carries a logical location
  (`issue #N`) and its URL in `properties`. GitHub code scanning requires a
  file location and will not ingest those results; they are for dashboards that
  accept logical locations (Azure DevOps, DefectDojo, SIEM ingestion).

An absolute URL in `artifactLocation.uri` looks like a file path to GitHub: it
converts it to a relative path, finds no such file, and rejects the upload when
the URI scheme does not match the checkout root. That is why the URL is never
used as the artifact location.

Nothing here decides anything: a SARIF consumer may annotate a PR, and a human
still decides.
"""
from __future__ import annotations

import json
import urllib.parse

from .render import problem_text

# Files that are rarely the point of a code review: prefer a source file as the
# anchor when the PR touches one, since that is where a reader looks first.
_DOC_SUFFIXES = (".md", ".rst", ".txt", ".adoc")

SARIF_VERSION = "2.1.0"
SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_NAME = "triagekit"

ISSUE_RULES = [
    {
        "id": "TK101",
        "name": "IssueNeedsInfo",
        "shortDescription": {"text": "Issue lacks what a maintainer needs to act"},
        "fullDescription": {"text": "No reproduction steps, versions or logs, or a very short body."},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK102",
        "name": "IssueProbableDuplicate",
        "shortDescription": {"text": "Issue looks like an earlier one"},
        "fullDescription": {"text": "Token overlap with an earlier issue is above the configured threshold."},
        "defaultConfiguration": {"level": "warning"},
    },
]

PR_RULES = [
    {
        "id": "TK201",
        "name": "PrEmptyDescription",
        "shortDescription": {"text": "Empty or boilerplate PR description"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK202",
        "name": "PrGenericTitle",
        "shortDescription": {"text": "Generic PR title"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK203",
        "name": "PrLargeDiff",
        "shortDescription": {"text": "Very large diff"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK204",
        "name": "PrNoLinkedIssue",
        "shortDescription": {"text": "PR does not link an issue"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK205",
        "name": "PrNoTests",
        "shortDescription": {"text": "Code changed without test files"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK206",
        "name": "PrLlmReview",
        "shortDescription": {"text": "Unverified LLM opinion: a concern tied to a changed file"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK207",
        "name": "PrReferenceNotFound",
        "shortDescription": {"text": "PR references a path or module that is not in the repository"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK208",
        "name": "PrLinkedIssueProblem",
        "shortDescription": {"text": "Linked issue does not exist, is a PR, or is closed"},
        "defaultConfiguration": {"level": "note"},
    },
    {
        "id": "TK209",
        "name": "PrEmptyDiff",
        "shortDescription": {"text": "PR changes no files"},
        "defaultConfiguration": {"level": "note"},
    },
]

# flag text as produced by pr.analyze_pr -> rule id
_PR_FLAG_RULES = (
    ("empty or boilerplate description", "TK201"),
    ("generic title", "TK202"),
    ("very large diff", "TK203"),
    ("no linked issue", "TK204"),
    ("changes code but no test files", "TK205"),
    ("references not found in the repository", "TK207"),
    ("linked issue problem", "TK208"),
    ("changes no files", "TK209"),
)


def _file_location(path: str) -> list:
    """A location code scanning can map to a committed file (repo-relative).

    The URI is percent-encoded: a path like "src/my file.py" has to be
    "src/my%20file.py" to be a valid URI, and code scanning matches on the
    decoded path.
    """
    return [{
        "physicalLocation": {
            "artifactLocation": {"uri": urllib.parse.quote(path, safe="/")},
            "region": {"startLine": 1},
        }
    }]


def anchor_file(files: list) -> "str | None":
    """Pick the file a PR result should point at.

    The first non-documentation file in the order GitHub returned the diff
    (which is the PR's own order), because a README that happens to sort first
    is not what the review is about. Falls back to the first file at all.
    """
    names = [f for f in files if f]
    for name in names:
        if not name.lower().endswith(_DOC_SUFFIXES):
            return name
    return names[0] if names else None


def _logical_location(name: str) -> list:
    """A location for something that is not a file, such as an issue."""
    return [{"logicalLocations": [{"fullyQualifiedName": name, "kind": "resource"}]}]


def _envelope(repo: str, rules: list, results: list) -> dict:
    return {
        "$schema": SCHEMA,
        "version": SARIF_VERSION,
        "runs": [{
            "tool": {"driver": {"name": TOOL_NAME, "rules": rules}},
            "automationDetails": {"id": f"{TOOL_NAME}/{repo}"},
            "results": results,
        }],
    }


def issues_sarif(reports: list, repo: str) -> dict:
    """SARIF for issue triage: issues that need info, and probable duplicates."""
    results = []
    for r in reports:
        if r.duplicate_of is not None:
            results.append({
                "ruleId": "TK102",
                "level": "warning",
                "message": {"text": f"#{r.number} {r.title} looks like a duplicate of #{r.duplicate_of}"},
                "locations": _logical_location(f"issue #{r.number}"),
                "properties": {"number": r.number, "score": r.score, "url": r.url,
                               "classification": r.classification, "duplicate_of": r.duplicate_of},
            })
        elif r.classification == "likely-needs-info":
            results.append({
                "ruleId": "TK101",
                "level": "note",
                "message": {"text": f"#{r.number} {r.title} needs more information (score {r.score}/100)"},
                "locations": _logical_location(f"issue #{r.number}"),
                "properties": {"number": r.number, "score": r.score, "url": r.url,
                               "classification": r.classification, "reasons": r.reasons},
            })
    return _envelope(repo, ISSUE_RULES, results)


def pr_sarif(report, repo: str) -> dict:
    """SARIF for one PR: one result per deterministic flag, plus LLM concerns."""
    url = getattr(report, "url", "") or ""
    anchor = anchor_file(getattr(report, "files", []))
    locations = _file_location(anchor) if anchor else _logical_location(f"pull #{report.number}")
    results = []
    for flag in report.flags:
        rule = next((rid for prefix, rid in _PR_FLAG_RULES if flag.startswith(prefix)), None)
        if rule is None:
            continue
        results.append({
            "ruleId": rule,
            "level": "note",
            "message": {"text": flag},
            "locations": locations,
            "properties": {"number": report.number, "author": report.author, "url": url,
                           "additions": report.additions, "deletions": report.deletions},
        })
    llm = getattr(report, "llm", None) or {}
    for problem in llm.get("problems") or []:
        file = problem.get("file") if isinstance(problem, dict) else None
        where = _file_location(file) if file and file in report.files else locations
        results.append({
            "ruleId": "TK206",
            "level": "note",
            "message": {"text": f"Unverified model opinion ({llm.get('verdict', 'unclear')}): "
                                + problem_text(problem)},
            "locations": where,
            "properties": {"number": report.number, "url": url, "model": llm.get("model"),
                           "verdict": llm.get("verdict")},
        })
    return _envelope(repo, PR_RULES, results)


def dumps(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=False)
