"""SARIF 2.1.0 output, so triage results can ride along in CI.

GitHub code scanning, Azure DevOps and most security dashboards ingest SARIF.
Triage findings are not tied to a source file, so each result points at the
issue or pull request URL with `startLine: 1`; the rule id says what triagekit
saw and `properties` carries the numbers behind it.

Nothing here decides anything: a SARIF consumer may annotate a PR, and a human
still decides.
"""
from __future__ import annotations

import json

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
        "shortDescription": {"text": "Advisory LLM review raised a concern"},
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
)


def _location(url: str) -> list:
    return [{
        "physicalLocation": {
            "artifactLocation": {"uri": url or "unknown"},
            "region": {"startLine": 1},
        }
    }]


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
                "locations": _location(r.url),
                "properties": {"number": r.number, "score": r.score,
                               "classification": r.classification, "duplicate_of": r.duplicate_of},
            })
        elif r.classification == "likely-needs-info":
            results.append({
                "ruleId": "TK101",
                "level": "note",
                "message": {"text": f"#{r.number} {r.title} needs more information (score {r.score}/100)"},
                "locations": _location(r.url),
                "properties": {"number": r.number, "score": r.score,
                               "classification": r.classification, "reasons": r.reasons},
            })
    return _envelope(repo, ISSUE_RULES, results)


def pr_sarif(report, repo: str) -> dict:
    """SARIF for one PR: one result per deterministic flag, plus LLM concerns."""
    url = getattr(report, "url", "") or ""
    results = []
    for flag in report.flags:
        rule = next((rid for prefix, rid in _PR_FLAG_RULES if flag.startswith(prefix)), None)
        if rule is None:
            continue
        results.append({
            "ruleId": rule,
            "level": "note",
            "message": {"text": flag},
            "locations": _location(url),
            "properties": {"number": report.number, "author": report.author,
                           "additions": report.additions, "deletions": report.deletions},
        })
    llm = getattr(report, "llm", None) or {}
    if llm.get("problems"):
        results.append({
            "ruleId": "TK206",
            "level": "note",
            "message": {"text": f"Advisory review ({llm.get('verdict', 'unclear')}): "
                                + "; ".join(llm["problems"])},
            "locations": _location(url),
            "properties": {"number": report.number, "model": llm.get("model"),
                           "verdict": llm.get("verdict")},
        })
    return _envelope(repo, PR_RULES, results)


def dumps(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=False)
