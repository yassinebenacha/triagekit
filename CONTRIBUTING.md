# Contributing to triagekit

Thanks for looking. This is a small tool with a narrow job: give a maintainer
signals about a PR or an issue, and never act on them.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]" ruff mypy
python -m pytest -q --cov        # fails below 80% coverage
ruff check src tests             # rules in pyproject.toml
mypy                             # settings in pyproject.toml
```

CI runs the same three on every PR (tests on Python 3.9 to 3.15), plus a
package build with `twine check` and a run of the Action itself.

The package itself has **no runtime dependencies** and only uses the standard
library. Please keep it that way: a new dependency needs a good reason in the
PR description. Tests may use pytest; linters are development tools only.

Try the CLI against a real repo:

```bash
python -m triagekit rep <github-user>
python -m triagekit issues --repo <owner/name> --limit 20
python -m triagekit comment --repo <owner/name> --pr <N> --dry-run   # what the Action would post
```

Set `GITHUB_TOKEN` to raise GitHub's rate limits (unauthenticated search allows
10 requests a minute).

Tests never touch the network. GitHub is faked with `tests/fakes.py`
(`FakeGitHub`, a route table) and, for the Action, with a local HTTP server in
`tests/test_action.py` that runs the real `action.yml` script. LLM replies are
faked with `llm_opener`. A change to detection rules needs a fixture that
shows the false positive it avoids as well as the case it catches
(`tests/fixtures/`, `tests/test_detection.py`).

## What a good PR looks like

- One change per PR, with a test that fails before and passes after.
- Behaviour changes go in the README or `docs/USAGE.md`.
- New flags are documented in `--help` and in `docs/USAGE.md`.
- Keep the tone of the existing docs: plain sentences, no marketing.

## Ground rules

- triagekit **reports, it never acts**: no closing, labelling, or editing other
  people's issues and PRs. The Action only comments.
- Untrusted text (PR bodies, diffs, issue text) is data. If it reaches an LLM
  prompt, it goes inside the nonce-delimited blocks, and the output is checked
  against the PR before it is shown, labelled as an opinion.
- Wording that lands in a public comment describes outcomes and facts, never
  intent: "mostly unmerged", not "spammer". See `docs/REPORTS.md`.
- A new check must say what it measured and where; when it cannot complete,
  it reports the limitation instead of guessing.
- Secrets come from the environment only, never from flags, files or code.

## Where help is useful

The roadmap in the README lists the larger items (review-cycle depth over
GraphQL, a scheduled digest step). Reports of false positives, with the PR or
issue they came from, are especially useful. Small fixes are welcome anywhere,
including typos and clearer error messages.

## Reporting a problem

Open an issue with the command you ran, the output, and your Python version.
For anything security-related, see [SECURITY.md](SECURITY.md) instead of opening
a public issue.
