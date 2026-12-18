import json

from triagekit.issues import IssueReport
from triagekit.pr import PRReport
from triagekit.sarif import SARIF_VERSION, issues_sarif, pr_sarif


def _issue(number, score, cls, dup=None):
    return IssueReport(number=number, title=f"issue {number}", score=score, classification=cls,
                       duplicate_of=dup, url=f"https://github.com/o/r/issues/{number}")


def test_issues_sarif_shape_and_results():
    reports = [
        _issue(1, 20, "likely-needs-info"),
        _issue(2, 80, "likely-actionable"),
        _issue(3, 90, "likely-actionable", dup=1),
    ]
    doc = issues_sarif(reports, "o/r")
    assert doc["version"] == SARIF_VERSION
    run = doc["runs"][0]
    assert run["tool"]["driver"]["name"] == "triagekit"
    assert run["automationDetails"]["id"] == "triagekit/o/r"
    ids = [r["ruleId"] for r in run["results"]]
    assert ids == ["TK101", "TK102"]  # needs-info, then duplicate; the actionable one is quiet
    dup = run["results"][1]
    assert dup["level"] == "warning"
    assert "duplicate of #1" in dup["message"]["text"]
    # an issue is not a file: logical location plus the URL, never a URL as a path
    loc = dup["locations"][0]
    assert "physicalLocation" not in loc
    assert loc["logicalLocations"][0]["fullyQualifiedName"] == "issue #3"
    assert dup["properties"]["url"].endswith("/issues/3")
    assert json.loads(json.dumps(doc))  # serializable


def test_pr_sarif_maps_flags_and_llm():
    report = PRReport(number=7, title="fix", author="dev", additions=2000, deletions=10,
                      files_changed=3, linked_issues=[], url="https://github.com/o/r/pull/7",
                      files=["src/core.py", "latest_contest.py"])
    report.flags = ["empty or boilerplate description", "very large diff (+2000/-10): costly to review",
                    "changes code but no test files"]
    report.llm = {"verdict": "likely-unrelated", "summary": "s", "model": "m", "dropped": 1,
                  "problems": [{"file": "latest_contest.py", "issue": "stub body", "evidence": "pass"},
                               {"file": "description", "issue": "claims a fix the diff does not make"}]}
    doc = pr_sarif(report, "o/r")
    results = doc["runs"][0]["results"]
    assert [r["ruleId"] for r in results] == ["TK201", "TK203", "TK205", "TK206", "TK206"]
    assert results[-2]["message"]["text"] == ('Unverified model opinion (likely-unrelated): '
                                              'latest_contest.py: stub body (quote: "pass")')
    # a problem is anchored at the file it names; one about the description at the PR anchor
    assert results[-2]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "latest_contest.py"
    assert results[-1]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "src/core.py"
    assert results[0]["properties"]["author"] == "dev"
    # anchored at a real repo-relative file so code scanning can map the alert
    uri = results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "src/core.py"
    assert results[0]["properties"]["url"].endswith("/pull/7")


def test_pr_sarif_without_flags_is_empty():
    report = PRReport(number=8, title="t", author="d", additions=1, deletions=1, files_changed=1)
    doc = pr_sarif(report, "o/r")
    assert doc["runs"][0]["results"] == []
    assert doc["runs"][0]["tool"]["driver"]["rules"]  # rules still declared


def test_pr_sarif_without_files_uses_logical_location():
    report = PRReport(number=9, title="t", author="d", additions=1, deletions=1, files_changed=0)
    report.flags = ["generic title says nothing about the change"]
    doc = pr_sarif(report, "o/r")
    loc = doc["runs"][0]["results"][0]["locations"][0]
    assert "physicalLocation" not in loc
    assert loc["logicalLocations"][0]["fullyQualifiedName"] == "pull #9"


def test_cli_sarif_flags_parse():
    from triagekit.cli import main
    import pytest
    # no network: a missing repo makes argparse fail before any call only if flags are wrong
    with pytest.raises(SystemExit):
        main(["issues", "--repo", "o/r", "--sarif", "--nope"])


def test_anchor_prefers_source_file_over_readme():
    from triagekit.sarif import anchor_file
    assert anchor_file(["README.md", "src/core.py"]) == "src/core.py"
    assert anchor_file(["docs/guide.rst", "notes.txt"]) == "docs/guide.rst"
    assert anchor_file(["README.md"]) == "README.md"
    assert anchor_file([]) is None


def test_pr_anchor_skips_readme_and_encodes_uri():
    report = PRReport(number=11, title="t", author="d", additions=2, deletions=1, files_changed=2,
                      files=["README.md", "src/my file.py"], url="https://github.com/o/r/pull/11")
    report.flags = ["empty or boilerplate description"]
    doc = pr_sarif(report, "o/r")
    uri = doc["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "src/my%20file.py"
