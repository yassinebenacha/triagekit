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
    monkeypatch.setattr(llm, "review_pr", lambda **k: {"verdict": "unclear", "problems": [], "summary": "s", "model": "m"})
    r = analyze_pr(FakeClient(), "o/r", 3, use_llm=True)
    assert r.llm["verdict"] == "unclear"


def test_config_thresholds_and_toggles():
    pr = {"title": "update", "body": "", "user": {"login": "x"},
          "additions": 150, "deletions": 10, "changed_files": 3, "html_url": "u"}
    files = [{"filename": "src/f.py", "status": "modified", "patch": "x"}]
    from triagekit.config import load_config
    import json, tempfile, pathlib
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
