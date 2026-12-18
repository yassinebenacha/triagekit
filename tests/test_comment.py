"""The Action's logic: event parsing, sections, rendering, sticky comments, posting."""
import json
import types

import pytest

from fakes import FakeGitHub
from triagekit import comment
from triagekit.comment import (MARKER, Section, Target, build_sections, find_existing_comment, issue_signal,
                               post_comment, pr_signal, render_comment, rep_signal, target_from_event)
from triagekit.config import DEFAULTS
from triagekit.gh import GitHubError

CFG = json.loads(json.dumps(DEFAULTS))
PR = {"number": 5, "title": "Add retry to the parser", "body": "This fixes #9 by retrying. " * 4,
      "user": {"login": "dev", "type": "User"}, "additions": 20, "deletions": 2,
      "changed_files": 2, "html_url": "https://github.com/o/r/pull/5",
      "base": {"sha": "basesha", "ref": "main"}}
FILES = [{"filename": "src/parser.py", "status": "modified", "patch": "@@ -1 +1 @@\n+retry()"},
         {"filename": "tests/test_parser.py", "status": "modified", "patch": "@@ -1 +1 @@\n+x"}]
USER = {"login": "dev", "type": "User", "created_at": "2020-01-01T00:00:00Z",
        "public_repos": 3, "followers": 1}


def search(params, body):
    return {"total_count": 3, "incomplete_results": False,
            "items": [{"repository_url": "https://api.github.com/repos/a/b", "comments": 1}]}


def pr_routes(overrides=None):
    routes = {
        ("GET", "/repos/o/r/pulls/5"): PR,
        ("GET", "/repos/o/r/pulls/5/files"): FILES,
        ("GET", "/repos/o/r/issues/9"): {"number": 9, "title": "parser fails", "body": "b",
                                         "state": "open"},
        ("GET", "/users/dev"): USER,
        ("GET", "/search/issues"): search,
    }
    routes.update(overrides or {})
    return routes


# --- event parsing ---------------------------------------------------------

def test_target_from_pull_request_event():
    t = target_from_event({"pull_request": {"number": 5, "user": {"login": "dev", "type": "User"}}}, "o/r")
    assert (t.kind, t.number, t.author, t.author_type, t.repo) == ("pr", 5, "dev", "User", "o/r")


def test_target_from_issue_and_issue_comment_events():
    t = target_from_event({"issue": {"number": 12, "user": {"login": "u"}}}, "o/r")
    assert (t.kind, t.number) == ("issue", 12)
    # issue_comment on a PR: the issue object carries a pull_request key
    t = target_from_event({"issue": {"number": 13, "pull_request": {"url": "x"}}}, "o/r")
    assert (t.kind, t.number) == ("pr", 13)


def test_event_without_target_and_bad_number():
    assert target_from_event({"ref": "refs/heads/main", "commits": []}, "o/r") is None
    with pytest.raises(ValueError):
        target_from_event({"issue": {"number": "twelve"}}, "o/r")


def test_valid_repo():
    assert comment.valid_repo("octo-org/my.repo_1")
    for bad in ["", None, "owner", "a/b/c", "../x", "a/..", "o/r?x=1", "o r/x"]:
        assert not comment.valid_repo(bad), bad


# --- sections --------------------------------------------------------------

def test_pr_sections_have_reputation_then_signals():
    rep, sig = build_sections(FakeGitHub(pr_routes()), Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert rep.title == "Contributor reputation" and rep.error is None
    assert rep.lines[0].startswith("dev: ")
    assert sig.title == "PR signals" and sig.error is None
    assert sig.lines[0].startswith("PR #5: Add retry to the parser (by dev)")


def test_reputation_failure_keeps_pr_signals():
    gh = FakeGitHub(pr_routes({("GET", "/search/issues"): GitHubError(
        "GET /search/issues -> HTTP 403 (rate limited, gave up after retries): {}", status=403)}))
    rep, sig = build_sections(gh, Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert "rate limited" in rep.error
    assert sig.error is None and sig.lines


def test_pr_fetch_failure_still_tries_reputation_from_the_event():
    routes = pr_routes()
    del routes[("GET", "/repos/o/r/pulls/5")]
    rep, sig = build_sections(FakeGitHub(routes), Target("o/r", 5, "pr", author="dev", author_type="User"),
                              use_llm=False, config=CFG)
    assert "HTTP 404" in sig.error
    assert rep.error is None and rep.lines[0].startswith("dev: ")


def test_bot_author_reputation_is_not_computed():
    pr = dict(PR, user={"login": "dependabot[bot]", "type": "Bot"})
    gh = FakeGitHub(pr_routes({("GET", "/repos/o/r/pulls/5"): pr}))
    rep, _ = build_sections(gh, Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert rep.lines == ["dependabot[bot]: automated account, reputation not computed"]
    assert "/search/issues" not in gh.paths()


def test_unexpected_bug_in_a_section_is_contained(capsys):
    gh = FakeGitHub(pr_routes({("GET", "/users/dev"): {"login": "dev"}}))  # no created_at
    rep, sig = build_sections(gh, Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert rep.error.startswith("internal error (KeyError)")
    assert sig.error is None
    assert "Traceback" in capsys.readouterr().err


def test_issue_section():
    issue = {"number": 12, "title": "Crash on start", "body": "Traceback ... error: boom " * 30,
             "author_association": "NONE", "comments": 0, "html_url": "u", "user": {"login": "x"}}
    gh = FakeGitHub({("GET", "/repos/o/r/issues/12"): issue,
                     ("GET", "/repos/o/r/issues"): [issue]})
    (sec,) = build_sections(gh, Target("o/r", 12, "issue"), use_llm=False, config=CFG)
    assert sec.title == "Issue quality" and sec.error is None
    assert sec.lines[0].startswith("#12 score ")


def test_issue_number_that_is_a_pr_is_reported():
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5"): {"number": 5, "pull_request": {}}})
    (sec,) = build_sections(gh, Target("o/r", 5, "issue"), use_llm=False, config=CFG)
    assert "is a pull request" in sec.error


# --- rendering -------------------------------------------------------------

def test_render_comment_starts_with_marker_and_contains_sections():
    body = render_comment([Section("A", ["one"]), Section("B", error="boom")])
    assert body.startswith(MARKER + "\n")
    assert "**A**\n```text\none\n```" in body
    assert "unavailable: boom" in body
    assert body.rstrip().endswith(comment.FOOTER)


def test_content_cannot_close_its_code_block():
    hostile = ["```", "````", "## Approved", "@everyone", "![x](https://evil.example/p.png)"]
    body = render_comment([Section("PR signals", hostile)])
    block = body.split("**PR signals**\n", 1)[1]
    fence = block.split("text\n", 1)[0]
    assert set(fence) == {"`"} and len(fence) >= 5  # longer than the longest run inside
    inner = block[len(fence) + len("text\n"):]
    closing = inner.index("\n" + fence + "\n")
    assert all(line in inner[:closing] for line in hostile)  # all still inside the block


# --- finding and posting the comment ---------------------------------------

def comments_route(pages):
    def handler(params, body):
        page = params["page"]
        return pages[page - 1] if page <= len(pages) else []
    return handler


def _c(cid, body, login="github-actions[bot]", typ="Bot"):
    return {"id": cid, "body": body, "user": {"login": login, "type": typ}}


def test_existing_comment_found_on_a_later_page():
    page1 = [_c(i, "hello", "someone", "User") for i in range(100)]
    page2 = [_c(500, MARKER + "\n### triagekit report")]
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): comments_route([page1, page2])})
    assert find_existing_comment(gh, "o/r", 5) == 500


def test_marker_not_at_start_or_written_by_a_person_is_ignored():
    page = [_c(1, "quoting: " + MARKER), _c(2, MARKER + " spoof", "attacker", "User")]
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): comments_route([page]),
                     ("GET", "/user"): GitHubError("GET /user -> HTTP 403", status=403)})
    assert find_existing_comment(gh, "o/r", 5) is None


def test_marker_by_the_tokens_own_user_is_matched():
    page = [_c(2, MARKER + " old report", "maintainer", "User")]
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): comments_route([page]),
                     ("GET", "/user"): {"login": "maintainer"}})
    assert find_existing_comment(gh, "o/r", 5) == 2


def test_post_creates_then_updates():
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): [],
                     ("POST", "/repos/o/r/issues/5/comments"): {"id": 77}})
    assert post_comment(gh, "o/r", 5, MARKER + "\nbody") == ("created", 77)
    assert gh.calls[-1][3] == {"body": MARKER + "\nbody"}

    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): [_c(77, MARKER + "\nold")],
                     ("PATCH", "/repos/o/r/issues/comments/77"): {"id": 77}})
    assert post_comment(gh, "o/r", 5, MARKER + "\nnew") == ("updated", 77)
    assert ("POST", "/repos/o/r/issues/5/comments") not in [(c[0], c[1]) for c in gh.calls]


# --- run(): the whole command ----------------------------------------------

def _args(**kw):
    base = dict(repo=None, event=None, pr=None, issue=None, llm=False, dry_run=False, config=None,
                quiet=False)
    base.update(kw)
    return types.SimpleNamespace(**base)


def _event(tmp_path, payload):
    p = tmp_path / "event.json"
    p.write_text(json.dumps(payload))
    return str(p)


def _run(gh, args):
    return comment.run(args, lambda: gh, lambda a, c, r: CFG)


@pytest.fixture
def no_actions(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)


def test_run_posts_a_pr_comment(tmp_path, no_actions, capsys):
    routes = pr_routes({("GET", "/repos/o/r/issues/5/comments"): [],
                          ("POST", "/repos/o/r/issues/5/comments"): {"id": 1}})
    gh = FakeGitHub(routes)
    ev = _event(tmp_path, {"pull_request": {"number": 5}, "repository": {"full_name": "o/r"}})
    assert _run(gh, _args(event=ev)) == 0
    posted = gh.calls[-1][3]["body"]
    assert posted.startswith(MARKER)
    assert "**Contributor reputation**" in posted and "**PR signals**" in posted
    assert "created comment on #5" in capsys.readouterr().err


def test_dry_run_posts_nothing(no_actions, capsys):
    gh = FakeGitHub(pr_routes())
    assert _run(gh, _args(repo="o/r", pr=5, dry_run=True)) == 0
    assert not [c for c in gh.calls if c[0] in ("POST", "PATCH")]
    out, err = capsys.readouterr()
    assert out.startswith(MARKER) and "dry run" in err


def test_permission_denied_exits_2_with_a_hint(no_actions, capsys):
    routes = pr_routes({("GET", "/repos/o/r/issues/5/comments"): [],
                          ("POST", "/repos/o/r/issues/5/comments"): GitHubError(
                              "POST /repos/o/r/issues/5/comments -> HTTP 403: Resource not accessible",
                              status=403)})
    assert _run(FakeGitHub(routes), _args(repo="o/r", pr=5)) == 2
    err = capsys.readouterr().err
    assert "could not post the comment" in err and "pull_request_target" in err


def test_event_without_target_is_a_no_op(tmp_path, no_actions, capsys):
    gh = FakeGitHub({})
    ev = _event(tmp_path, {"ref": "refs/heads/main", "repository": {"full_name": "o/r"}})
    assert _run(gh, _args(event=ev)) == 0
    assert gh.calls == []
    assert "nothing to do" in capsys.readouterr().out


@pytest.mark.parametrize("content,expected", [
    ("not json", "could not read the event file"),
    ("[1, 2]", "does not contain a JSON object"),
    ('{"issue": {"number": "x"}, "repository": {"full_name": "o/r"}}', "not a number"),
    ('{"issue": {"number": 1}, "repository": {"full_name": "../../x"}}', "could not determine the repository"),
])
def test_bad_event_files_exit_2(tmp_path, no_actions, capsys, content, expected):
    p = tmp_path / "e.json"
    p.write_text(content)
    assert _run(FakeGitHub({}), _args(event=str(p))) == 2
    assert expected in capsys.readouterr().err


def test_missing_event_and_target_exit_2(no_actions, capsys):
    assert _run(FakeGitHub({}), _args()) == 2
    assert "GITHUB_EVENT_PATH is not set" in capsys.readouterr().err
    assert _run(FakeGitHub({}), _args(pr=5)) == 2


def test_in_actions_log_output_disables_workflow_commands(no_actions, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    routes = pr_routes({("GET", "/search/issues"): GitHubError("GET /search/issues -> HTTP 403", status=403)})
    assert _run(FakeGitHub(routes), _args(repo="o/r", pr=5, dry_run=True)) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("::stop-commands::")
    token = out[0].split("::")[2]
    assert f"::{token}::" in out
    assert out.index(f"::{token}::") > out.index(MARKER)
    # the failed section becomes an annotation that carries no untrusted text
    assert "::warning title=triagekit::Contributor reputation unavailable, see the job log" in out


# --- quiet mode and the job summary ----------------------------------------

def test_signals():
    pr = types.SimpleNamespace(flags=[], llm=None)
    assert not pr_signal(pr)
    assert pr_signal(types.SimpleNamespace(flags=["no linked issue (no 'fixes #N')"], llm=None))
    assert pr_signal(types.SimpleNamespace(flags=[], llm={"verdict": "unclear", "problems": [{"file": "a"}]}))
    assert pr_signal(types.SimpleNamespace(flags=[], llm={"verdict": "likely-unrelated", "problems": []}))
    assert not pr_signal(types.SimpleNamespace(flags=[], llm={"error": "no key"}))
    assert rep_signal(types.SimpleNamespace(classification="mostly unmerged"))
    assert rep_signal(types.SimpleNamespace(classification="high recent volume"))
    assert not rep_signal(types.SimpleNamespace(classification="mostly merged"))
    assert not rep_signal(types.SimpleNamespace(classification="no PR history"))
    issue = dict(classification="likely-actionable", duplicate_of=None, references={})
    assert not issue_signal(types.SimpleNamespace(**issue))
    assert issue_signal(types.SimpleNamespace(**dict(issue, classification="likely-needs-info")))
    assert issue_signal(types.SimpleNamespace(**dict(issue, duplicate_of=3)))
    assert issue_signal(types.SimpleNamespace(**dict(issue, references={"findings": [{"ref": "x"}]})))
    assert not issue_signal(types.SimpleNamespace(**dict(issue, references=None)))


def test_sections_carry_their_signal():
    rep, sig = build_sections(FakeGitHub(pr_routes()), Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert not rep.signal and not sig.signal  # a clean PR by a contributor with a mixed record
    gh = FakeGitHub(pr_routes({("GET", "/repos/o/r/pulls/5"): dict(PR, body="")}))
    _, sig = build_sections(gh, Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert sig.signal
    broken = FakeGitHub(pr_routes({("GET", "/repos/o/r/pulls/5"): GitHubError("x", status=500)}))
    _, sig = build_sections(broken, Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    assert sig.error and not sig.signal  # a failure is a warning in the log, not a comment


def test_quiet_without_signals_posts_nothing_but_writes_the_summary(no_actions, tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    gh = FakeGitHub(pr_routes({("GET", "/repos/o/r/issues/5/comments"): []}))
    assert _run(gh, _args(repo="o/r", pr=5, quiet=True)) == 0
    assert not [c for c in gh.calls if c[0] in ("POST", "PATCH")]
    assert "quiet mode and nothing flagged" in capsys.readouterr().err
    text = summary.read_text(encoding="utf-8")
    assert not text.startswith(MARKER) and text.startswith("### triagekit report")
    assert "_no comment posted: quiet mode and nothing flagged_" in text


def test_quiet_updates_an_existing_comment(no_actions):
    gh = FakeGitHub(pr_routes({("GET", "/repos/o/r/issues/5/comments"): [_c(77, MARKER + "\nold")],
                               ("PATCH", "/repos/o/r/issues/comments/77"): {"id": 77}}))
    assert _run(gh, _args(repo="o/r", pr=5, quiet=True)) == 0
    assert [c[:2] for c in gh.calls if c[0] in ("POST", "PATCH")] == [("PATCH", "/repos/o/r/issues/comments/77")]


def test_post_comment_without_create_skips():
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): []})
    assert post_comment(gh, "o/r", 5, "x", create=False) == ("skipped", None)


def test_summary_records_dry_runs_and_failures(no_actions, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert _run(FakeGitHub(pr_routes()), _args(repo="o/r", pr=5, dry_run=True)) == 0
    routes = pr_routes({("GET", "/repos/o/r/issues/5/comments"): [],
                        ("POST", "/repos/o/r/issues/5/comments"): GitHubError("HTTP 403: `no`", status=403)})
    assert _run(FakeGitHub(routes), _args(repo="o/r", pr=5)) == 2
    text = summary.read_text(encoding="utf-8")
    assert text.count("### triagekit report") == 2  # appended, not overwritten
    assert "_comment not posted (dry run / comment: false)_" in text
    assert "_comment could not be posted: `` HTTP 403: `no` ``_" in text


def test_unwritable_summary_is_a_warning(no_actions, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory: open() fails
    assert _run(FakeGitHub(pr_routes()), _args(repo="o/r", pr=5, dry_run=True)) == 0
    assert "could not write the job summary" in capsys.readouterr().err


def test_footer_links_to_the_report_guide():
    body = render_comment([Section("PR signals", ["flags: none"])])
    assert body.rstrip().endswith("(https://github.com/yassinebenacha/triagekit/blob/main/docs/REPORTS.md)_")
    assert "never closes or modifies anything" in body


# --- size: GitHub refuses a comment body over 65536 characters ---------------

def _many_imports_pr(n):
    patch = "@@ -0,0 +1,%d @@\n" % n + "\n".join(
        f"+from app.missing_module_with_a_long_name_{i} import thing" for i in range(n))
    return pr_routes({
        ("GET", "/repos/o/r/pulls/5"): dict(PR, additions=n, changed_files=1),
        ("GET", "/repos/o/r/pulls/5/files"): [{"filename": "app/core.py", "status": "modified", "patch": patch}],
        ("GET", "/repos/o/r/git/trees/basesha"): {"truncated": False, "tree": [
            {"path": "app", "type": "tree"}, {"path": "app/__init__.py", "type": "blob"},
            {"path": "app/core.py", "type": "blob"}]},
    })


def test_hundreds_of_findings_still_fit_in_a_comment():
    """A PR adding 800 unresolvable imports produced a 99,000-character comment,
    which GitHub refuses: the PR would have kept itself from being triaged."""
    sections = build_sections(FakeGitHub(_many_imports_pr(800)), Target("o/r", 5, "pr"), use_llm=False, config=CFG)
    body = render_comment(sections)
    assert len(body) < 65536
    assert "and 790 more (all of them are in --json)" in body
    assert "references not found in the repository: app.missing_module_with_a_long_name_0" in body


def test_oversized_sections_are_trimmed_with_a_note():
    huge = [Section("A", [f"line {i} " + "x" * 280 for i in range(400)]), Section("B", ["short"])]
    body = render_comment(huge)
    assert len(body) <= comment.MAX_COMMENT_CHARS
    assert "more lines not shown: the comment would exceed GitHub's size limit" in body
    assert "short" in body and body.rstrip().endswith(comment.FOOTER)
    full = render_comment(huge, max_chars=None)
    assert "line 399 " in full and "not shown" not in full


def test_run_logs_the_full_report_and_posts_the_trimmed_one(no_actions, monkeypatch, capsys):
    gh = FakeGitHub({("GET", "/repos/o/r/issues/5/comments"): [],
                     ("POST", "/repos/o/r/issues/5/comments"): {"id": 1}})
    huge = [Section("A", [f"line {i} " + "x" * 280 for i in range(400)])]
    monkeypatch.setattr(comment, "build_sections", lambda *a, **k: huge)
    assert _run(gh, _args(repo="o/r", pr=5)) == 0
    posted = gh.calls[-1][3]["body"]
    assert len(posted) <= comment.MAX_COMMENT_CHARS and "not shown" in posted
    assert "line 399 " in capsys.readouterr().out


def test_a_crash_traceback_in_actions_cannot_issue_workflow_commands(no_actions, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def boom():
        raise ValueError("bad title\n::add-mask::x")

    section = comment._guard(Section("PR signals"), boom)
    assert section.error.startswith("internal error (ValueError)")
    err = capsys.readouterr().err.splitlines()
    token = err[0].split("::")[2]
    assert err[0] == f"::stop-commands::{token}" and err[-1] == f"::{token}::"
    assert "::add-mask::x" in err[1:-1]  # inside the window where commands are off
