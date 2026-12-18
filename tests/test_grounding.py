"""Reference checks against the repository: paths, imports, linked issues, versions."""
import json

import pytest

from fakes import FakeGitHub
from triagekit import sarif
from triagekit.config import DEFAULTS
from triagekit.gh import GitHubError
from triagekit.grounding import (Grounding, IssueGrounder, RepoTree, added_lines, check_linked_issues,
                                 ground_pr, mentioned_paths, site_package_paths)
from triagekit.issues import score_issue, triage_issue
from triagekit.pr import analyze_pr

CFG = json.loads(json.dumps(DEFAULTS))
BASE_FILES = [
    "README.md", "pyproject.toml",
    "src/triagekit/__init__.py", "src/triagekit/cli.py", "src/triagekit/gh.py",
    "src/triagekit/sub/__init__.py", "src/triagekit/sub/helpers.py", "src/triagekit/_speedups.c",
    "tests/test_cli.py",
    "web/src/util.ts", "web/src/components/index.tsx", "web/src/api.ts",
]


def tree_response(files=BASE_FILES, truncated=False):
    return {"sha": "basesha", "truncated": truncated,
            "tree": [{"path": f, "type": "blob"} for f in files]}


def tree(files=BASE_FILES):
    return RepoTree(files)


# --- extraction --------------------------------------------------------------

def test_mentioned_paths():
    text = ("See src/triagekit/cli.py:12 and `.github/workflows/ci.yml`. Not https://x.org/a/b.py, "
            "not /home/me/app/main.py, not github.com/o/r.git, not and/or, not 1/2.5.")
    assert mentioned_paths(text) == ["src/triagekit/cli.py", ".github/workflows/ci.yml"]


def test_mentioned_paths_ignore_html_comments():
    assert mentioned_paths("<!-- e.g. src/foo/bar.py -->") == []


def test_site_package_paths():
    tb = ('File "/usr/lib/python3/site-packages/triagekit/magic.py", line 3\n'
          'File "C:\\Python311\\Lib\\site-packages\\requests\\sessions.py", line 9')
    assert site_package_paths(tb) == ["triagekit/magic.py", "requests/sessions.py"]


def test_added_lines_tracks_new_file_line_numbers():
    patch = "@@ -1,3 +10,4 @@\n context\n-old\n+new one\n context\n+new two\n\\ No newline at end of file"
    assert list(added_lines(patch)) == [(11, "new one"), (13, "new two")]


# --- paths -------------------------------------------------------------------

@pytest.mark.parametrize("path,missing", [
    ("src/triagekit/cli.py", False),        # exists
    ("triagekit/cli.py", False),            # suffix of an existing path
    ("src/triagekit/magic.py", True),       # project directory exists, file does not
    ("triagekit/magic.py", True),
    ("my_app/views.py", False),             # directory not in the repo: the reporter's own code
    ("src/main.rs", False),                 # generic one-segment parent: says nothing
    ("src/triagekit/sub", False),           # a directory
])
def test_path_checks(path, missing):
    from triagekit.grounding import _check_paths
    g = Grounding()
    _check_paths(tree(), [path], "issue", g)
    assert bool(g.findings) is missing


# --- PR imports --------------------------------------------------------------

def pr_files(name, added, status="modified", **extra):
    patch = "@@ -1,1 +1,%d @@\n" % len(added) + "\n".join("+" + a for a in added)
    return dict(filename=name, status=status, patch=patch, **extra)


def ground(files, body="", linked=(), routes=None):
    gh = FakeGitHub({("GET", "/repos/o/r/git/trees/basesha"): tree_response(), **(routes or {})})
    pr = {"base": {"sha": "basesha", "ref": "main"}}
    g, fetched = ground_pr(gh, "o/r", pr, files, body, list(linked))
    return g, gh


@pytest.mark.parametrize("line,found", [
    ("from triagekit.magic import wand", "triagekit.magic"),
    ("import triagekit.nothere as n", "triagekit.nothere"),
    ("from triagekit.sub import helpers", None),
    ("from triagekit.sub.helpers import x", None),
    ("from triagekit._speedups import fast", None),   # compiled from _speedups.c
    ("from triagekit._version import version", None),  # generated at build time
    ("from triagekit.proto_pb2 import Msg", None),     # generated protobuf
    ("import requests", None),                         # third-party: not checked
    ("from os import path", None),
    ("from . import cli", None),                       # may be an attribute of __init__
    ("from .gh import GitHubClient", None),
    ("from .ghost import Thing", ".ghost"),
    ("from ..triagekit.cli import main", None),
])
def test_python_import_checks(line, found):
    g, _ = ground([pr_files("src/triagekit/new.py", [line], status="added")])
    refs = [f.ref for f in g.of_kind("unresolved_import")]
    assert refs == ([found] if found else [])
    if found:
        assert g.findings[0].source == "src/triagekit/new.py:1"


def test_module_added_by_the_pr_resolves_and_removed_one_does_not():
    files = [pr_files("src/triagekit/wand.py", ["X = 1"], status="added"),
             pr_files("src/triagekit/new.py", ["from triagekit.wand import X", "from triagekit.gh import y"]),
             {"filename": "src/triagekit/gh.py", "status": "removed", "patch": ""}]
    g, _ = ground(files)
    assert [f.ref for f in g.findings] == ["triagekit.gh"]


@pytest.mark.parametrize("line,found", [
    ("import { x } from './util'", None),            # util.ts
    ("import Comp from './components'", None),       # components/index.tsx
    ("import { a } from './api.js'", None),          # TypeScript ESM: api.ts on disk
    ("import './styles.css?inline'", "./styles.css?inline"),
    ("const m = require('./missing')", "./missing"),
    ("export * from './gone'", "./gone"),
    ("import React from 'react'", None),             # package: not checked
    ("import x from '../../../outside'", None),      # leaves the repository
])
def test_js_import_checks(line, found):
    g, _ = ground([pr_files("web/src/feature.ts", [line], status="added")])
    assert [f.ref for f in g.findings] == ([found] if found else [])


def test_pr_description_paths_are_checked_against_base_plus_pr():
    files = [pr_files("src/triagekit/wand.py", ["X = 1"], status="added")]
    g, _ = ground(files, body="Adds src/triagekit/wand.py and updates src/triagekit/spell.py")
    assert [f.ref for f in g.findings] == ["src/triagekit/spell.py"]
    assert g.findings[0].source == "PR description"
    assert g.checked_against == "base main plus this PR's files"


# --- linked issues -----------------------------------------------------------

def test_linked_issue_checks():
    routes = {
        ("GET", "/repos/o/r/issues/1"): {"number": 1, "state": "open"},
        ("GET", "/repos/o/r/issues/2"): {"number": 2, "state": "closed"},
        ("GET", "/repos/o/r/issues/3"): {"number": 3, "state": "open", "pull_request": {}},
        ("GET", "/repos/o/r/issues/5"): GitHubError("GET /repos/o/r/issues/5 -> HTTP 500", status=500),
    }
    g = Grounding()
    fetched = check_linked_issues(FakeGitHub(routes), "o/r", [1, 2, 3, 4, 5], g)
    details = [f.detail for f in g.findings]
    assert details == ["links #2, which is already closed",
                       "links #3, which is a pull request, not an issue",
                       "links #4, which does not exist in this repository"]
    assert sorted(fetched) == [1, 2, 3]
    assert "could not check linked issue #5" in g.limitations[0]


def test_only_five_linked_issues_are_checked():
    g = Grounding()
    gh = FakeGitHub({("GET", f"/repos/o/r/issues/{n}"): {"number": n, "state": "open"} for n in range(1, 8)})
    check_linked_issues(gh, "o/r", list(range(1, 8)), g)
    assert len(gh.calls) == 5 and "first 5" in g.limitations[0]


# --- limits are reported, not guessed ----------------------------------------

def test_truncated_tree_means_no_path_or_import_findings():
    gh = FakeGitHub({("GET", "/repos/o/r/git/trees/basesha"): tree_response(truncated=True),
                     ("GET", "/repos/o/r/issues/9"): {"number": 9, "state": "open"}})
    g, _ = ground_pr(gh, "o/r", {"base": {"sha": "basesha"}},
                     [pr_files("src/x.py", ["from triagekit.magic import y"])], "mentions src/triagekit/no.py", [9])
    assert g.findings == []
    assert "truncated" in g.limitations[0]
    assert ("GET", "/repos/o/r/issues/9") in [(c[0], c[1]) for c in gh.calls]  # links still checked


def test_unreadable_tree_is_a_limitation():
    gh = FakeGitHub({})
    g, _ = ground_pr(gh, "o/r", {"base": {"sha": "basesha"}}, [], "", [])
    assert "could not read the repository tree" in g.limitations[0]
    g, _ = ground_pr(gh, "o/r", {}, [], "", [])
    assert "unknown" in g.limitations[0]


# --- analyze_pr flags and SARIF ----------------------------------------------

PR = {"number": 5, "title": "Add wand", "body": "Fixes #9 and #9 only. Adds a careful wand to the spells.",
      "user": {"login": "dev", "type": "User"}, "additions": 3, "deletions": 0, "changed_files": 2,
      "html_url": "u", "base": {"sha": "basesha", "ref": "main"}}


def pr_client(issue9):
    return FakeGitHub({
        ("GET", "/repos/o/r/pulls/5"): PR,
        ("GET", "/repos/o/r/pulls/5/files"): [
            pr_files("src/triagekit/new.py", ["from triagekit.magic import wand", "from .ghost import g"],
                     status="added"),
            pr_files("tests/test_new.py", ["import triagekit.new"], status="added")],
        ("GET", "/repos/o/r/git/trees/basesha"): tree_response(),
        ("GET", "/repos/o/r/issues/9"): issue9,
    })


def test_analyze_pr_turns_findings_into_flags_and_sarif():
    r = analyze_pr(pr_client(GitHubError("GET /repos/o/r/issues/9 -> HTTP 404", status=404)), "o/r", 5, config=CFG)
    assert "references not found in the repository: triagekit.magic, .ghost" in r.flags
    assert "linked issue problem: links #9, which does not exist in this repository" in r.flags
    assert r.grounding["findings"][0]["source"] == "src/triagekit/new.py:1"
    ids = [x["ruleId"] for x in sarif.pr_sarif(r, "o/r")["runs"][0]["results"]]
    assert "TK207" in ids and "TK208" in ids


def test_grounding_can_be_switched_off():
    cfg = dict(CFG, grounding=False)
    gh = pr_client({"number": 9, "state": "open"})
    r = analyze_pr(gh, "o/r", 5, config=cfg)
    assert r.grounding is None
    assert not any(p.startswith("/repos/o/r/git/trees") for p in gh.paths())


def test_linked_issue_fetched_by_grounding_is_reused_for_the_llm(monkeypatch):
    import triagekit.llm as llm
    seen = {}
    monkeypatch.setattr(llm, "review_pr", lambda **k: seen.update(k) or {
        "verdict": "unclear", "problems": [], "summary": "", "model": "m"})
    gh = pr_client({"number": 9, "state": "open", "title": "wand broken", "body": "details"})
    analyze_pr(gh, "o/r", 5, use_llm=True, config=CFG)
    assert gh.paths().count("/repos/o/r/issues/9") == 1
    assert "wand broken" in seen["issue_context"]


# --- issues ------------------------------------------------------------------

def issue_client(tags=None, tags_error=None, meta=None):
    routes = {
        ("GET", "/repos/o/triagekit"): meta if meta is not None else {"default_branch": "main"},
        ("GET", "/repos/o/triagekit/git/trees/main"): tree_response(),
    }
    if tags_error is not None:
        routes[("GET", "/repos/o/triagekit/tags")] = tags_error
    elif tags is not None:
        routes[("GET", "/repos/o/triagekit/tags")] = lambda p, b: tags if p["page"] == 1 else []
    return FakeGitHub(routes)


def check(text, **kw):
    gh = issue_client(**kw)
    return IssueGrounder(gh, "o/triagekit").check({"title": "t", "body": text}), gh


def test_issue_paths_and_traceback():
    g, _ = check('Crash in src/triagekit/magic.py\nFile "/venv/lib/site-packages/triagekit/spell.py", line 1\n'
                 'File "/venv/lib/site-packages/requests/api.py", line 2')
    assert [f.ref for f in g.findings] == ["src/triagekit/magic.py", "triagekit/spell.py"]
    assert g.checked_against == "default branch main"


@pytest.mark.parametrize("text,found", [
    ("on triagekit 0.5.1 it crashes", None),
    ("triagekit==0.5", None),            # a released series
    ("triagekit version 9.9.0", "9.9.0"),
    ("pip install triagekit@1.0.0", "1.0.0"),
    ("python-triagekit 7.0.0", None),     # another project's name
])
def test_issue_versions_against_tags(text, found):
    g, _ = check(text, tags=[{"name": "v0.5.1"}, {"name": "v0.5.0"}, {"name": "v0.4.0"}])
    assert [f.ref for f in g.of_kind("unknown_version")] == ([found] if found else [])


def test_versions_not_checked_without_tags_or_with_too_many():
    g, _ = check("triagekit 9.9.9", tags=[])
    assert g.findings == [] and "no tags" in g.limitations[0]
    many = [{"name": f"v1.{i}.0"} for i in range(100)]
    gh = issue_client()
    gh.routes[("GET", "/repos/o/triagekit/tags")] = many
    g = IssueGrounder(gh, "o/triagekit").check({"title": "t", "body": "triagekit 9.9.9"})
    assert g.findings == [] and "more tags than were listed" in g.limitations[0]
    g, _ = check("triagekit 9.9.9", tags_error=GitHubError("GET tags -> HTTP 500", status=500))
    assert g.findings == [] and "could not list tags" in g.limitations[0]


def test_issue_grounder_fetches_tree_and_tags_once():
    gh = issue_client(tags=[{"name": "v0.5.1"}])
    grounder = IssueGrounder(gh, "o/triagekit")
    for text in ["triagekit 0.5.1", "triagekit 9.0.0", "src/triagekit/x.py"]:
        grounder.check({"title": "t", "body": text})
    assert gh.paths().count("/repos/o/triagekit/git/trees/main") == 1
    assert gh.paths().count("/repos/o/triagekit/tags") == 1


def test_unreadable_repository_is_a_limitation():
    g, _ = check("src/triagekit/magic.py", meta=GitHubError("GET /repos/o/triagekit -> HTTP 403", status=403))
    assert g.findings == [] and "could not read the repository" in g.limitations[0]


def test_references_are_reasons_but_do_not_change_the_score():
    issue = {"number": 3, "title": "Crash", "body": "Crash in src/triagekit/magic.py with triagekit 9.9.9",
             "author_association": "NONE", "comments": 0, "html_url": "u"}
    gh = issue_client(tags=[{"name": "v0.5.1"}])
    gh.routes[("GET", "/repos/o/triagekit/issues/3")] = issue
    gh.routes[("GET", "/repos/o/triagekit/issues")] = [issue]
    r = triage_issue(gh, "o/triagekit", 3, config=CFG)
    assert r.score == score_issue(issue).score
    assert "mentions src/triagekit/magic.py, which is not in the repository (default branch main)" in r.reasons
    assert any("triagekit 9.9.9, which is not a tag" in x for x in r.reasons)
    assert len(r.references["findings"]) == 2



def test_issue_reasons_list_at_most_five_reference_findings():
    from triagekit.grounding import Finding, Grounding
    from triagekit.issues import IssueReport, _attach_references

    class Grounder:
        def check(self, issue):
            return Grounding("default branch main", 8,
                             [Finding("missing_path", f"src/x{i}.py", f"mentions src/x{i}.py", "issue")
                              for i in range(8)], [])

    report = IssueReport(number=1, title="t", score=50, classification="needs-review", reasons=[])
    _attach_references(report, {}, Grounder())
    assert len(report.reasons) == 6
    assert report.reasons[-1] == "and 3 more references not found (all of them are in --json)"
    assert len(report.references["findings"]) == 8
