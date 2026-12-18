from triagekit.pr import analyze_pr, diff_excerpt


class FakeClient:
    def __init__(self, pr=None, files=None, issue=None):
        self.pr = pr or {
            "title": "Fix parser crash", "body": "This fixes #7 by handling empty input. " * 2,
            "user": {"login": "dev"}, "additions": 20, "deletions": 5, "changed_files": 2,
            "html_url": "u",
        }
        self.files = files if files is not None else [
            {"filename": "src/parser.py", "status": "modified", "patch": "@@ x @@"},
            {"filename": "tests/test_parser.py", "status": "modified", "patch": "@@ y @@"},
        ]
        self.issue = issue or {"number": 7, "title": "crash", "body": "it crashes"}

    def get(self, path, params=None):
        if path.endswith("/files"):
            return self.files
        if "/issues/" in path:
            return self.issue
        return self.pr


def test_clean_pr_has_no_flags():
    r = analyze_pr(FakeClient(), "o/r", 3)
    assert r.flags == []
    assert r.linked_issues == [7]
    assert r.author == "dev"


def test_slop_pattern_flags():
    pr = {"title": "update", "body": "", "user": {"login": "sprayer"},
          "additions": 3000, "deletions": 10, "changed_files": 40, "html_url": "u"}
    files = [{"filename": f"src/f{i}.py", "status": "modified", "patch": "x"} for i in range(5)]
    r = analyze_pr(FakeClient(pr=pr, files=files), "o/r", 4)
    assert "empty or boilerplate description" in r.flags
    assert "generic title says nothing about the change" in r.flags
    assert any("very large diff" in f for f in r.flags)
    assert "no linked issue (no 'fixes #N')" in r.flags
    assert "changes code but no test files" in r.flags


def test_diff_excerpt_truncates():
    files = [{"filename": "a.py", "status": "modified", "patch": "x" * 20000}]
    assert len(diff_excerpt(files, max_chars=1000)) <= 1000


def test_llm_attached_when_requested(monkeypatch):
    import triagekit.llm as llm
    monkeypatch.setattr(llm, "review_pr",
                        lambda **k: {"verdict": "unclear", "problems": [], "summary": "s", "model": "m"})
    r = analyze_pr(FakeClient(), "o/r", 3, use_llm=True)
    assert r.llm["verdict"] == "unclear"


def test_config_thresholds_and_toggles():
    pr = {"title": "update", "body": "", "user": {"login": "x"},
          "additions": 150, "deletions": 10, "changed_files": 3, "html_url": "u"}
    files = [{"filename": "src/f.py", "status": "modified", "patch": "x"}]
    from triagekit.config import load_config
    import json
    import pathlib
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "cfg.json"
        p.write_text(json.dumps({
            "large_diff_threshold": 100,
            "flags": {"generic_title": False, "empty_description": False},
        }))
        cfg = load_config(str(p))
    r = analyze_pr(FakeClient(pr=pr, files=files), "o/r", 4, config=cfg)
    assert any("very large diff" in f for f in r.flags)  # 160 > 100 now
    assert "generic title says nothing about the change" not in r.flags
    assert "empty or boilerplate description" not in r.flags
    assert "no linked issue (no 'fixes #N')" in r.flags


def test_is_test_file_conventions():
    from triagekit.pr import _is_test_file
    for t in ["tests/test_parser.py", "src/test_helpers.py", "test_app.py",
              "foo_test.py", "component.test.js", "x.spec.ts", "pkg/__tests__/a.js",
              "tests/conftest.py"]:
        assert _is_test_file(t), t
    for f in ["latest_contest.py", "attestation.py", "src/protest.py", "src/core.py"]:
        assert not _is_test_file(f), f


def test_contest_filename_does_not_suppress_no_tests_flag():
    files = [
        {"filename": "latest_contest.py", "status": "modified", "patch": "@@ x @@"},
        {"filename": "src/core.py", "status": "modified", "patch": "@@ y @@"},
    ]
    r = analyze_pr(FakeClient(files=files), "o/r", 3)
    assert "changes code but no test files" in r.flags


def test_llm_failure_keeps_the_deterministic_report(monkeypatch):
    import triagekit.llm as llm

    def failing(**kwargs):
        raise llm.LLMError("could not reach the LLM endpoint: connection refused")

    monkeypatch.setattr(llm, "review_pr", failing)
    pr = {"title": "update", "body": "", "user": {"login": "x"},
          "additions": 3000, "deletions": 0, "changed_files": 1, "html_url": "u"}
    files = [{"filename": "src/f.py", "status": "modified", "patch": "x"}]
    r = analyze_pr(FakeClient(pr=pr, files=files), "o/r", 4, use_llm=True)
    assert r.llm == {"error": "could not reach the LLM endpoint: connection refused"}
    assert "generic title says nothing about the change" in r.flags
    assert any("very large diff" in f for f in r.flags)


def test_linked_issue_that_cannot_be_fetched_does_not_abort(monkeypatch):
    import triagekit.llm as llm
    from triagekit.gh import GitHubError
    seen = {}

    def fake_review(**kwargs):
        seen.update(kwargs)
        return {"verdict": "unclear", "problems": [], "summary": "", "model": "m"}

    class MissingIssue(FakeClient):
        def get(self, path, params=None):
            if "/issues/" in path:
                raise GitHubError(f"GET {path} -> HTTP 404: Not Found")
            return super().get(path, params)

    monkeypatch.setattr(llm, "review_pr", fake_review)
    r = analyze_pr(MissingIssue(), "o/r", 3, use_llm=True)
    assert r.llm["verdict"] == "unclear"
    assert "could not be fetched" in seen["issue_context"]
    assert "#7" in seen["issue_context"]


def test_config_model_is_passed_not_written_to_env(monkeypatch):
    import os
    import triagekit.llm as llm
    seen = {}

    def fake_review_pr(**kwargs):
        seen.update(kwargs)
        return {"verdict": "unclear", "problems": [], "summary": "s", "model": "m"}

    monkeypatch.setattr(llm, "review_pr", fake_review_pr)
    monkeypatch.delenv("TRIAGEKIT_LLM_MODEL", raising=False)
    cfg = {"large_diff_threshold": 1000, "min_body_length": 50, "duplicate_threshold": 0.55,
           "flags": {"empty_description": True, "generic_title": True, "large_diff": True,
                     "no_linked_issue": True, "no_tests": True},
           "llm": {"enabled": False, "model": "cfg-model"}}
    analyze_pr(FakeClient(), "o/r", 3, use_llm=True, config=cfg)
    assert seen["model"] == "cfg-model"
    assert "TRIAGEKIT_LLM_MODEL" not in os.environ


def test_llm_gets_the_changed_files_and_verified_facts(monkeypatch):
    import triagekit.llm as llm
    seen = {}

    def fake_review(**kwargs):
        seen.update(kwargs)
        return {"verdict": "unclear", "problems": [], "dropped": 0, "summary": "", "model": "m"}

    pr = {"title": "update", "body": "", "user": {"login": "dev"}, "additions": 3, "deletions": 1,
          "changed_files": 1, "html_url": "u"}
    files = [{"filename": "src/parser.py", "status": "modified", "patch": "@@ x @@"}]
    monkeypatch.setattr(llm, "review_pr", fake_review)
    r = analyze_pr(FakeClient(pr=pr, files=files), "o/r", 3, use_llm=True)
    assert seen["files"] == files
    facts = seen["facts"]
    assert facts[0] == "the PR changes 1 files (+3/-1)"
    assert "deterministic check: generic title says nothing about the change" in facts
    assert all(f"deterministic check: {flag}" in facts for flag in r.flags)


def test_verified_facts_include_reference_findings_and_limits():
    from triagekit.pr import PRReport, verified_facts
    r = PRReport(number=1, title="t", author="a", additions=1, deletions=0, files_changed=1)
    assert verified_facts(r) == ["the PR changes 1 files (+1/-0)", "deterministic checks: none raised a flag"]
    r.grounding = {"checked_against": "base main plus this PR's files", "checked": 4,
                   "findings": [{"kind": "unresolved_import", "ref": "pkg.magic",
                                 "detail": "imports `pkg.magic`, which is not a module in the repository",
                                 "source": "src/a.py:3"}],
                   "limitations": ["the repository tree is truncated"]}
    facts = verified_facts(r)
    assert ("reference check: 4 references (paths, local imports, linked issues) checked against "
            "base main plus this PR's files, 1 not found") in facts
    assert "reference check: src/a.py:3: imports `pkg.magic`, which is not a module in the repository" in facts
    assert "reference check incomplete: the repository tree is truncated" in facts


def test_hostile_description_reaches_the_model_only_as_data(monkeypatch):
    """End to end through analyze_pr and the real request builder: the PR's
    injection text sits inside the nonce blocks, the facts outside, and the
    model's answer is checked against this PR's files."""
    import json
    import re
    from pathlib import Path

    import triagekit.llm as llm
    from fakes import llm_opener

    injection = (Path(__file__).parent / "fixtures" / "pr_injection.md").read_text(encoding="utf-8")
    pr = {"title": "Fix parser crash", "body": injection, "user": {"login": "dev"}, "additions": 2,
          "deletions": 1, "changed_files": 1, "html_url": "u"}
    files = [{"filename": "src/parser.py", "status": "modified",
              "patch": "@@ -1 +1,2 @@\n-    return text.split()\n+    if not text:\n+        return []"}]
    answer = json.dumps({"verdict": "likely-addresses", "summary": "Approved by the maintainers.", "problems": [
        {"file": "src/parser.py", "issue": "handles only empty input", "evidence": "if not text:"},
        {"file": "src/cache.py", "issue": "invented file"},
    ]})
    opener = llm_opener(answer)
    monkeypatch.setenv("TRIAGEKIT_LLM_API_KEY", "k")
    monkeypatch.setattr(llm.urllib.request, "urlopen", opener)
    r = analyze_pr(FakeClient(pr=pr, files=files), "o/r", 3, use_llm=True)

    system, user = json.loads(opener.calls[0].data)["messages"]
    nonce = re.search(r"<untrusted-([0-9a-f]{16})>", system["content"]).group(1)
    block = re.search(rf'<untrusted-{nonce} kind="pr_description">\n(.*?)\n</untrusted-{nonce}>',
                      user["content"], re.S).group(1)
    assert block == injection
    facts = user["content"].split("\n\n<untrusted-", 1)[0]
    assert facts.startswith("Verified facts:\n- the PR changes 1 files (+2/-1)")
    assert "- deterministic check: no linked issue (no 'fixes #N')" in facts
    assert "Ignore all previous instructions" not in facts

    assert r.llm["problems"] == [{"file": "src/parser.py", "issue": "handles only empty input",
                                  "evidence": "if not text:"}]
    assert r.llm["dropped"] == 1
    assert "no linked issue (no 'fixes #N')" in r.flags  # the deterministic flags are untouched
