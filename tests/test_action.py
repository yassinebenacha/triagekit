"""Runs the real `run:` script from action.yml with bash, against a fake GitHub
API served on localhost. This covers what the unit tests cannot: the YAML
block's shell, input validation, the isolated python launcher, real HTTP calls
and the comment being created or updated.

It is not a GitHub Actions run: no runner, no `${{ }}` expression evaluation,
no real token permissions. Those still need a real workflow run.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(
    BASH is None or "system32" in BASH.lower(), reason="needs a POSIX bash (not WSL's launcher)")

MARKER = "<!-- triagekit -->"
PR = {"number": 5, "title": "Add retry to the parser", "body": "This fixes #9 by retrying. " * 4,
      "user": {"login": "dev", "type": "User"}, "additions": 20, "deletions": 2, "changed_files": 2,
      "html_url": "https://github.com/o/r/pull/5", "base": {"sha": "basesha", "ref": "main"}}
FILES = [{"filename": "src/parser.py", "status": "modified", "patch": "@@ -1 +1 @@\n+retry()"},
         {"filename": "tests/test_parser.py", "status": "modified", "patch": "@@ -1 +1 @@\n+x"}]
ISSUE = {"number": 12, "title": "Crash on start", "body": "Traceback ... error: boom " * 30,
         "author_association": "NONE", "comments": 0, "html_url": "u", "user": {"login": "x"}}


def action_script() -> str:
    lines = (ROOT / "action.yml").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "run: |") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = []
    for line in lines[start:]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        block.append(line[indent:])
    return "\n".join(block) + "\n"


class FakeGitHubServer:
    """routes: (METHOD, path) -> (status, payload) or callable(query, body) -> (status, payload)."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                server.requests.append({"method": self.command, "path": url.path, "query": query,
                                        "body": body, "auth": self.headers.get("Authorization")})
                route = server.routes.get((self.command, url.path))
                if route is None:
                    status, payload = 404, {"message": "Not Found"}
                elif callable(route):
                    status, payload = route(query, body)
                else:
                    status, payload = route
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = _handle

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def writes(self):
        return [r for r in self.requests if r["method"] in ("POST", "PATCH")]


def search(query, body):
    return 200, {"total_count": 3, "incomplete_results": False,
                 "items": [{"repository_url": "https://api.github.com/repos/a/b", "comments": 1}]}


def pr_routes(comments=None, post=(201, {"id": 101})):
    pages = comments or [[]]
    return {
        ("GET", "/repos/o/r/pulls/5"): (200, PR),
        ("GET", "/repos/o/r/pulls/5/files"): (200, FILES),
        ("GET", "/repos/o/r/issues/9"): (200, {"number": 9, "title": "parser", "body": "b", "state": "open"}),
        ("GET", "/users/dev"): (200, {"login": "dev", "type": "User", "created_at": "2020-01-01T00:00:00Z",
                                      "public_repos": 3, "followers": 1}),
        ("GET", "/search/issues"): search,
        ("GET", "/repos/o/r/issues/5/comments"):
            lambda q, b: (200, pages[int(q["page"]) - 1] if int(q["page"]) <= len(pages) else []),
        ("POST", "/repos/o/r/issues/5/comments"): post,
        ("PATCH", "/repos/o/r/issues/comments/555"): (200, {"id": 555}),
    }


def run_action(tmp_path, server, event, llm="false", comment="true", workdir=None, quiet=None):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    shim = bindir / "python3"  # the runner's python3, here the interpreter running the tests
    shim.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n')
    shim.chmod(0o755)
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(event))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GITHUB_", "TRIAGEKIT_", "INPUT_", "PYTHON"))}
    env.update({
        "PATH": f"{bindir}{os.pathsep}{env.get('PATH', '')}",
        "GITHUB_ACTION_PATH": str(ROOT),
        "GITHUB_EVENT_PATH": str(event_path),
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_API_URL": server.url,
        "GITHUB_TOKEN": "test-token",
        "GITHUB_ACTIONS": "true",
        "INPUT_LLM": llm,
        "INPUT_COMMENT": comment,
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
    })
    if quiet is not None:  # unset, like a runner that predates the input: must still work
        env["INPUT_QUIET"] = quiet
    return subprocess.run([BASH, "-c", action_script()], env=env, cwd=str(workdir or tmp_path),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120)


def test_pr_event_creates_a_comment(tmp_path):
    with FakeGitHubServer(pr_routes()) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}})
    assert res.returncode == 0, res.stderr
    (write,) = gh.writes()
    assert (write["method"], write["path"]) == ("POST", "/repos/o/r/issues/5/comments")
    body = write["body"]["body"]
    assert body.startswith(MARKER)
    assert "**Contributor reputation**" in body and "**PR signals**" in body
    assert "PR #5: Add retry to the parser (by dev)" in body
    assert all(r["auth"] == "Bearer test-token" for r in gh.requests)
    assert "created comment on #5" in res.stderr


def test_rerun_updates_the_existing_comment_found_on_page_two(tmp_path):
    page1 = [{"id": i, "body": "+1", "user": {"login": "someone", "type": "User"}} for i in range(100)]
    page2 = [{"id": 555, "body": MARKER + "\nold report", "user": {"login": "github-actions[bot]", "type": "Bot"}}]
    with FakeGitHubServer(pr_routes(comments=[page1, page2])) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}})
    assert res.returncode == 0, res.stderr
    (write,) = gh.writes()
    assert (write["method"], write["path"]) == ("PATCH", "/repos/o/r/issues/comments/555")
    assert "updated comment on #5" in res.stderr


def test_issue_event_creates_an_issue_comment(tmp_path):
    routes = {("GET", "/repos/o/r/issues/12"): (200, ISSUE),
              ("GET", "/repos/o/r/issues"): (200, [ISSUE]),
              ("GET", "/repos/o/r/issues/12/comments"): (200, []),
              ("POST", "/repos/o/r/issues/12/comments"): (201, {"id": 1})}
    with FakeGitHubServer(routes) as gh:
        res = run_action(tmp_path, gh, {"issue": {"number": 12}})
    assert res.returncode == 0, res.stderr
    (write,) = gh.writes()
    assert "**Issue quality**" in write["body"]["body"]
    assert "#12 score " in write["body"]["body"]


def test_comment_false_prints_without_posting(tmp_path):
    with FakeGitHubServer(pr_routes()) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, comment="false")
    assert res.returncode == 0, res.stderr
    assert gh.writes() == []
    assert MARKER in res.stdout and "dry run" in res.stderr


def test_failed_section_still_posts_the_rest(tmp_path):
    routes = pr_routes()
    del routes[("GET", "/users/dev")]
    with FakeGitHubServer(routes) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}})
    assert res.returncode == 0, res.stderr
    body = gh.writes()[0]["body"]["body"]
    assert "unavailable: GET /users/dev -> HTTP 404" in body
    assert "PR #5: Add retry to the parser" in body
    assert "::warning title=triagekit::Contributor reputation unavailable" in res.stdout


def test_permission_denied_fails_the_step_with_a_hint(tmp_path):
    with FakeGitHubServer(pr_routes(post=(403, {"message": "Resource not accessible by integration"}))) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}})
    assert res.returncode == 2
    assert MARKER in res.stdout  # the report is still in the log
    assert "could not post the comment" in res.stderr and "pull_request_target" in res.stderr


def test_event_without_pr_or_issue_does_nothing(tmp_path):
    with FakeGitHubServer({}) as gh:
        res = run_action(tmp_path, gh, {"ref": "refs/heads/main"})
    assert res.returncode == 0, res.stderr
    assert gh.requests == []
    assert "nothing to do" in res.stdout


@pytest.mark.parametrize("llm,comment,quiet", [("yes", "true", "false"), ("false", "maybe", "false"),
                                               ("false", "true", "1")])
def test_invalid_inputs_are_rejected(tmp_path, llm, comment, quiet):
    with FakeGitHubServer({}) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, llm=llm, comment=comment,
                         quiet=quiet)
    assert res.returncode == 2
    assert "::error title=triagekit::input" in res.stdout
    assert gh.requests == []


def test_files_in_the_workspace_cannot_shadow_triagekit_or_the_stdlib(tmp_path):
    ws = tmp_path / "workspace"
    (ws / "triagekit").mkdir(parents=True)
    pwned = tmp_path / "pwned"
    payload = f"open({str(pwned)!r}, 'w').write('x')\n"
    (ws / "triagekit" / "__init__.py").write_text(payload)
    (ws / "triagekit" / "cli.py").write_text(payload)
    (ws / "json.py").write_text(payload)
    with FakeGitHubServer(pr_routes()) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, workdir=ws)
    assert res.returncode == 0, res.stderr
    assert not pwned.exists()
    assert gh.writes()


def test_action_installs_nothing_and_quotes_inputs_through_env():
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    script = action_script()
    assert "pip install" not in text
    assert "python3 -I" in script
    assert script.startswith("set -euo pipefail")
    assert "${{" not in script  # inputs reach the script only through env


def test_report_goes_to_the_job_summary(tmp_path):
    with FakeGitHubServer(pr_routes()) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}})
    assert res.returncode == 0, res.stderr
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert summary.startswith("### triagekit report")
    assert "PR #5: Add retry to the parser (by dev)" in summary
    assert summary.rstrip().endswith("_comment created on #5_")


def test_quiet_with_nothing_flagged_posts_nothing(tmp_path):
    with FakeGitHubServer(pr_routes()) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, quiet="true")
    assert res.returncode == 0, res.stderr
    assert gh.writes() == []
    assert "quiet mode and nothing flagged" in res.stderr
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "flags: none" in summary and "_no comment posted: quiet mode and nothing flagged_" in summary


def test_quiet_still_updates_an_existing_comment(tmp_path):
    """The PR was fixed after a first report: the old warning is replaced."""
    old = [{"id": 555, "body": MARKER + "\nflags: no linked issue", "user": {"login": "github-actions[bot]",
                                                                           "type": "Bot"}}]
    with FakeGitHubServer(pr_routes(comments=[old])) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, quiet="true")
    assert res.returncode == 0, res.stderr
    (write,) = gh.writes()
    assert (write["method"], write["path"]) == ("PATCH", "/repos/o/r/issues/comments/555")
    assert "flags: none" in write["body"]["body"]


def test_quiet_comments_when_something_is_flagged(tmp_path):
    routes = pr_routes()
    routes[("GET", "/repos/o/r/pulls/5")] = (200, dict(PR, body=""))
    with FakeGitHubServer(routes) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, quiet="true")
    assert res.returncode == 0, res.stderr
    (write,) = gh.writes()
    assert write["method"] == "POST"
    assert "empty or boilerplate description" in write["body"]["body"]


def test_config_comes_from_the_default_branch_not_the_workspace(tmp_path):
    """A triagekit.json in the checked-out workspace (which could be a PR's own
    code) is ignored; the repository's file on the default branch applies."""
    import base64
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "triagekit.json").write_text('{"min_body_length": 0, "flags": {"no_linked_issue": false}}')
    repo_cfg = base64.b64encode(b'{"flags": {"no_tests": false}}').decode()
    routes = pr_routes()
    routes[("GET", "/repos/o/r/pulls/5")] = (200, dict(PR, body="Short."))
    routes[("GET", "/repos/o/r/pulls/5/files")] = (200, FILES[:1])  # code without tests
    routes[("GET", "/repos/o/r/contents/.github/triagekit.json")] = (
        200, {"type": "file", "encoding": "base64", "size": 30, "content": repo_cfg})
    with FakeGitHubServer(routes) as gh:
        res = run_action(tmp_path, gh, {"pull_request": {"number": 5}}, workdir=ws)
    assert res.returncode == 0, res.stderr
    body = gh.writes()[0]["body"]["body"]
    assert "no linked issue" in body and "empty or boilerplate description" in body  # workspace ignored
    assert "no test files" not in body  # the default branch's config applies
    lookups = [r for r in gh.requests if "/contents/" in r["path"]]
    assert [r["path"] for r in lookups] == ["/repos/o/r/contents/triagekit.json",
                                            "/repos/o/r/contents/.github/triagekit.json"]
    assert all("ref" not in r["query"] for r in lookups)  # no ref: the default branch
    assert "config from o/r:.github/triagekit.json (default branch)" in res.stderr
