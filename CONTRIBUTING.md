# Contributing to triagekit

Thanks for looking. This is a small tool with a narrow job: give a maintainer
signals about a PR or an issue, and never act on them.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install pytest
PYTHONPATH=src python -m pytest -q
```

The package itself has **no runtime dependencies** and only uses the standard
library. Please keep it that way: a new dependency needs a good reason in the
PR description. Tests may use pytest.

Try the CLI against a real repo:

```bash
PYTHONPATH=src python -m triagekit.cli rep <github-user>
PYTHONPATH=src python -m triagekit.cli issues --repo <owner/name> --limit 20
```

Set `GITHUB_TOKEN` to raise GitHub's rate limits (unauthenticated search allows
10 requests a minute).

## What a good PR looks like

- One change per PR, with a test that fails before and passes after.
- Behaviour changes go in the README or `docs/USAGE.md`.
- New flags are documented in `--help` and in `docs/USAGE.md`.
- Keep the tone of the existing docs: plain sentences, no marketing.

## Ground rules

- triagekit **reports, it never acts**: no closing, labelling, or editing other
  people's issues and PRs. The Action only comments.
- Untrusted text (PR bodies, diffs, issue text) is data. If it reaches an LLM
  prompt, it stays advisory and the output is validated before it is shown.
- Secrets come from the environment only, never from flags, files or code.

## Where help is useful

The roadmap in the README lists the larger items (review-cycle depth over
GraphQL, SARIF output, a scheduled digest step). Small fixes are welcome
anywhere, including typos and clearer error messages.

## Reporting a problem

Open an issue with the command you ran, the output, and your Python version.
For anything security-related, see [SECURITY.md](SECURITY.md) instead of opening
a public issue.
