"""Detection-quality regressions: templates, boilerplate, duplicates, PR flags.

Fixtures in tests/fixtures are modelled on how GitHub renders issue forms
(`### Label` + value, `_No response_` for an empty field) and on GitHub's
default issue template; the PR template is this repository's own.
"""
from pathlib import Path

import pytest

from triagekit.issues import find_duplicates, issue_kind, score_issue
from triagekit.pr import analyze_pr, is_code_file, parse_links
from triagekit.text import clean_body

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
BLANK_FORM = (FIX / "issue_form_blank.md").read_text(encoding="utf-8")
PR_TEMPLATE = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")


def issue(number, title, body, **extra):
    return {"number": number, "title": title, "body": body, "author_association": "NONE",
            "comments": 0, "html_url": f"u{number}", **extra}


# --- clean_body --------------------------------------------------------------

def test_clean_body_keeps_written_content_and_drops_the_template():
    out = clean_body(BLANK_FORM.format(current="app crashes on save"))
    assert [line for line in out.splitlines() if line.strip()] == [
        "### Current Behavior", "app crashes on save"]


def test_clean_body_keeps_a_label_followed_by_content():
    body = "Steps to reproduce:\n1. pip install x\n2. run y\n\nOS:\nBrowser:\n"
    assert clean_body(body) == "Steps to reproduce:\n1. pip install x\n2. run y"


def test_clean_body_of_this_repos_pr_template_is_empty():
    assert clean_body(PR_TEMPLATE) == ""


# --- issue scoring -----------------------------------------------------------

def test_blank_issue_form_needs_info_instead_of_actionable():
    r = score_issue(issue(10, "bug", BLANK_FORM.format(current="it doesnt work")))
    assert r.classification == "likely-needs-info"
    assert "contains reproduction steps" not in r.reasons
    assert "mentions version/environment" not in r.reasons
    assert any("beyond the issue template" in x for x in r.reasons)


def test_filled_issue_form_is_actionable():
    r = score_issue(issue(11, "CLI crashes when saving a non-ASCII file name",
                          (FIX / "issue_form_filled.md").read_text(encoding="utf-8")))
    assert r.classification == "likely-actionable", r.reasons
    assert {"contains reproduction steps", "mentions version/environment",
            "includes logs, errors or code blocks"} <= set(r.reasons)


def test_github_default_template_left_in_place_needs_info():
    r = score_issue(issue(12, "Bug", (FIX / "issue_default_template_untouched.md").read_text(encoding="utf-8")))
    assert r.classification == "likely-needs-info", r.reasons
    assert "contains reproduction steps" not in r.reasons


def test_labelled_feature_request_is_scored_as_one():
    fr = issue(20, "Add a --since option to export", (FIX / "feature_request.md").read_text(encoding="utf-8"),
               labels=[{"name": "enhancement"}])
    r = score_issue(fr)
    assert r.kind == "feature"
    assert r.classification in ("needs-review", "likely-actionable"), r.reasons
    assert {"explains the motivation or use case", "proposes how it could work"} <= set(r.reasons)


def test_unlabelled_feature_request_gets_a_hint_not_a_guess():
    body = (FIX / "feature_request.md").read_text(encoding="utf-8")
    r = score_issue(issue(21, "Add a --since option to export", body))
    assert r.kind == "report"
    assert any("a label such as 'enhancement'" in x for x in r.reasons)


def test_short_feature_request_still_needs_info():
    r = score_issue(issue(22, "[Feature] dark mode", "pls add dark mode"))
    assert r.kind == "feature" and r.classification == "likely-needs-info"


@pytest.mark.parametrize("labels,title,kind", [
    ([{"name": "type: feature"}], "x", "feature"),
    (["enhancement"], "x", "feature"),
    ([{"name": "bug"}], "x", "report"),
    ([], "feat(cli): add --since", "feature"),
    ([], "[Feature Request] export filter", "feature"),
    ([], "Crash when adding a user", "report"),
])
def test_issue_kind(labels, title, kind):
    assert issue_kind({"labels": labels, "title": title})[0] == kind


@pytest.mark.parametrize("text,expected", [
    ("unit conversion is slow", False),
    ("it took 1.5 seconds", False),
    ("requests 2.31.0 on Python 3.11", True),
    ("Windows 11, node 20", True),
    ("v1.2.3", True),
    ("which version are you on?", True),
])
def test_version_detection(text, expected):
    r = score_issue(issue(1, "t", text))
    assert ("mentions version/environment" in r.reasons) is expected


# --- duplicates --------------------------------------------------------------

def test_unrelated_issues_from_the_same_form_are_not_duplicates():
    issues = [issue(101, "Crash when saving file", BLANK_FORM.format(current="app crashes on save")),
              issue(102, "Dark mode colors wrong", BLANK_FORM.format(current="dark theme is too dark")),
              issue(103, "Login button misaligned", BLANK_FORM.format(current="button is off by a few pixels"))]
    assert find_duplicates(issues) == {}


def test_real_duplicates_from_the_same_form_are_still_found():
    text = "Saving a project with a non-ASCII file name crashes the CLI with EILSEQ illegal byte sequence"
    issues = [issue(201, "CLI crashes saving non-ASCII file name", BLANK_FORM.format(current=text)),
              issue(202, "CLI crashes saving non-ASCII file name", BLANK_FORM.format(current=text + " again"))]
    assert find_duplicates(issues) == {202: 201}


def test_too_little_text_is_never_a_duplicate():
    assert find_duplicates([issue(1, "it broke", ""), issue(2, "it broke again", "")]) == {}


# --- PR signals --------------------------------------------------------------

class FakeClient:
    def __init__(self, body, files, title="Improve the parser"):
        self.body, self.files, self.title = body, files, title

    def get(self, path, params=None):
        if path.endswith("/files"):
            return self.files
        return {"title": self.title, "body": self.body, "user": {"login": "x"},
                "additions": 3, "deletions": 1, "changed_files": len(self.files), "html_url": "u"}


CODE = [{"filename": "src/core.py", "status": "modified", "patch": "@@ x @@"}]


def flags(body, files=CODE):
    return analyze_pr(FakeClient(body, files), "o/r", 1).flags


def test_untouched_pr_template_is_boilerplate_and_its_example_is_not_a_link():
    f = flags(PR_TEMPLATE)
    assert any(x.startswith("empty or boilerplate description: only template text") for x in f)
    assert "no linked issue (no 'fixes #N')" in f  # the template's "Fixes #123" is in a comment


def test_filled_pr_template_is_not_boilerplate():
    f = flags((FIX / "pr_template_filled.md").read_text(encoding="utf-8"))
    assert not any(x.startswith("empty or boilerplate") for x in f)
    assert "no linked issue (no 'fixes #N')" not in f


@pytest.mark.parametrize("body,same,other", [
    ("Fixes #12", [12], []),
    ("fixes: #12", [12], []),
    ("Closes octo/other#3", [], ["octo/other#3"]),
    ("Resolves https://github.com/o/r/issues/7", [7], []),
    ("Resolves https://github.com/O/R/issues/8", [8], []),
    ("fixed #4 and fixes #5", [4, 5], []),
    ("prefixes #9 and see #10", [], []),
    ("<!-- Fixes #123 -->", [], []),
])
def test_link_parsing(body, same, other):
    assert parse_links(body, "o/r") == (same, other)


def test_cross_repo_link_counts_as_linked():
    f = flags("Closes octo/other#3, a careful description of the change goes here.")
    assert "no linked issue (no 'fixes #N')" not in f


@pytest.mark.parametrize("files,flagged", [
    (["README.md"], False),
    (["docs/guide.rst", "CHANGELOG.md"], False),
    (["package-lock.json"], False),
    ([".github/workflows/ci.yml"], False),
    (["pyproject.toml", "requirements.txt"], False),
    (["src/core.py"], True),
    (["lib/index.ts"], True),
    (["src/core.py", "tests/test_core.py"], False),
    (["Makefile"], False),
])
def test_no_tests_flag_only_for_source_code(files, flagged):
    f = flags("A careful description of this change, long enough to count as written.",
              [{"filename": n, "status": "modified", "patch": "x"} for n in files])
    assert ("changes code but no test files" in f) is flagged


def test_is_code_file():
    assert is_code_file("a/b/c.py") and is_code_file("X.TSX")
    assert not is_code_file("README") and not is_code_file("a.md") and not is_code_file(".env")


def test_empty_diff_is_flagged():
    class Empty(FakeClient):
        def get(self, path, params=None):
            if path.endswith("/files"):
                return []
            return {"title": "fix: 7 security issues", "body": "A long description of seven fixes. " * 3,
                    "user": {"login": "x"}, "additions": 0, "deletions": 0, "changed_files": 0,
                    "html_url": "u"}
    f = analyze_pr(Empty("", []), "o/r", 1).flags
    assert "changes no files: the PR has an empty diff" in f
    assert "changes no files: the PR has an empty diff" not in flags("A careful description, long enough.")
