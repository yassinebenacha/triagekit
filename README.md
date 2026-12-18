# triagekit

[![CI](https://github.com/yassinebenacha/triagekit/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/yassinebenacha/triagekit/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/yassinebenacha/triagekit/branch/main/graph/badge.svg)](https://codecov.io/gh/yassinebenacha/triagekit)
[![PyPI version](https://img.shields.io/pypi/v/triagekit.svg)](https://pypi.org/project/triagekit/)
[![Python versions](https://img.shields.io/pypi/pyversions/triagekit.svg)](https://pypi.org/project/triagekit/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Triage tools for maintainers drowning in issues and AI-slop PRs.**

Open-source maintainers are being flooded. curl's maintainer Daniel Stenberg
wrote that about 20% of the security reports submitted to curl in 2025 were AI
slop, with only about 5% genuine vulnerabilities
([daniel.haxx.se](https://daniel.haxx.se/blog/2025/07/14/death-by-a-thousand-slops/));
Godot and the Vue ecosystem report the same about PRs (see
[docs/VALIDATION.md](docs/VALIDATION.md) for the research). triagekit
gives maintainers the two signals they asked for:

1. **`triagekit rep <user>`** — cross-project contributor reputation from
   public GitHub data: what happened to the user's PRs in repositories they do
   not own (merged, closed without merge, still open), PR volume in the last
   90 days, distinct repos touched, review-depth proxy (avg comments per PR),
   account age. "2 of 32 decided PRs merged" vs "73 of 86 merged" at a glance.
2. **`triagekit issues --repo owner/name`** — quality scores for open issues
   (repro steps? versions? logs?), measured on what the reporter wrote rather
   than the issue template, plus duplicate detection, so the actionable
   reports float to the top.
3. **`triagekit pr --repo owner/name --number N`** — deterministic PR signals
   (empty or template-only description, empty diff, giant diff, no tests,
   generic title, no linked issue) plus an **optional LLM review**, labelled
   as an unverified model opinion, that judges whether the diff plausibly does
   what the PR claims. The model gets the PR's text as delimited data, and
   every problem it reports must name a file the PR changes, with any quote
   checked against the diff.
4. **Reference checks against the repository** (in `pr`, `issues` and the
   Action): paths a PR or issue mentions, modules a PR's new imports name,
   linked issues, and project versions an issue cites are looked up in the
   repository's own tree, issues and tags. "imports `pkg.magic`, which is not
   a module in the repository", "links #99, which does not exist", "mentions
   requests 9.9.0, which is not a tag": facts, with the line they came from.
5. **`triagekit digest --repo owner/name [--since 7d]`** — a markdown digest of
   the whole queue: counts by classification, most actionable reports, likely
   needs-info, probable duplicates. Built for weekly maintainer sweeps.

Python 3.9+, standard library only, MIT licensed. The core is deterministic
and free; the LLM review is opt-in and works with any OpenAI-compatible
endpoint (keys from environment variables only).

## Documentation

- [docs/USAGE.md](docs/USAGE.md): the `rep`, `issues` and `pr` commands and
  their flags, SARIF output, the `triagekit.json` policy file, and the Action.
- [docs/REPORTS.md](docs/REPORTS.md): how to read a report, what each line
  does not mean, and the known false positives.
- [docs/DESIGN.md](docs/DESIGN.md): the design principles, including why
  triagekit advises instead of acting.
- [docs/VALIDATION.md](docs/VALIDATION.md): dated research note on the problem
  triagekit addresses, with sources.
- [CHANGELOG.md](CHANGELOG.md): what changed in each release.

## Install

```bash
pip install triagekit
# or without installing:
PYTHONPATH=src python -m triagekit.cli --help
```

Set `GITHUB_TOKEN` (optional) to raise API rate limits. Never put tokens in
code, config files or CI logs.

## Usage

```bash
triagekit rep someuser
triagekit rep someuser --json

triagekit issues --repo owner/name --limit 100 --explain
triagekit issues --repo owner/name --json

triagekit pr --repo owner/name --number 42
triagekit pr --repo owner/name --number 42 --llm   # plus an LLM opinion
```

For `--llm`:

```bash
export TRIAGEKIT_LLM_API_KEY=...                              # any OpenAI-compatible provider
export TRIAGEKIT_LLM_BASE_URL=https://api.openai.com/v1       # optional
export TRIAGEKIT_LLM_MODEL=gpt-4o-mini                        # optional
```

If the LLM call fails, triagekit still prints the deterministic signals, says
why the review is missing, and exits 0.

`rep` example output:

```
torvalds: mostly merged
  PRs in repositories they do not own: 73 merged, 13 closed without merge, 1 open
  4 repositories in the last 87 PRs, 2 PRs in the last 90 days, 2.6 comments per PR on average
  account: 5584 days old, 13 public repos, 334180 followers
  - 73 of 86 decided PRs merged (85%): at least 5 merged and 50% or more
  - PRs to repositories the user owns are not counted; open PRs do not count against the merge rate
  (past outcomes in other repositories, not a judgment of this PR or its author)
```

`issues` example output:

```
score       #  class               title
   95       12  likely-actionable   Crash on startup with config file
   20       15  likely-needs-info   it broke (dup of #12)
```

## As a GitHub Action

triagekit ships as a composite Action that comments a triage report on PRs
and issues (contributor reputation, PR signals, reference checks, LLM opinion
optional):

```yaml
# .github/workflows/triage.yml
name: triagekit
on:
  pull_request_target:
    types: [opened, edited, synchronize, reopened]
  issues:
    types: [opened, edited, reopened]
permissions:
  contents: read
  pull-requests: write
  issues: write
jobs:
  triage:
    runs-on: ubuntu-latest
    steps:
      - uses: yassinebenacha/triagekit@e225877d68401e7c4251df8b2f2b97b7b4721aa2
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
          quiet: "false" # "true": comment only when something is flagged
          llm: "false"   # set "true" + llm-api-key: ${{ secrets.TRIAGEKIT_LLM_API_KEY }} for the LLM opinion
```

Full example in [examples/triage.yml](examples/triage.yml). The comment is
sticky: re-runs (an edit, a new push) update it instead of reposting, so a
problem the author fixed disappears from it. With `quiet: "true"` nothing is
posted while nothing is flagged. The report also goes to the job summary.
`triagekit.json` is read from your default branch, so a PR cannot switch
checks off for itself. triagekit comments; it never closes, labels or modifies
anything.

The Action installs nothing: it runs the standard-library-only package from
its own pinned source with the runner's `python3` (3.9+, present on
GitHub-hosted runners). If one part of the report fails (say the search API is
rate limited), that part says `unavailable: <reason>` and the rest is still
posted. Reproduce a comment locally with
`triagekit comment --repo owner/name --pr 42 --dry-run`.

**Pin the commit SHA, not `@main`.** `pull_request_target` gives that job your
repository's write token and it runs on pull requests you have not reviewed. A
branch or tag that can move would let later commits run with that token before
you have read them. Pin a SHA and bump it when you upgrade.

## Design principles

- **Transparent heuristics.** Every score lists its reasons. No black boxes.
- **Reputation, not detection.** "AI detection" is a losing game; outcomes
  (merge rate, review engagement) are not.
- **Advise, never act.** triagekit reports; it does not close issues or PRs.
- **New contributors are not penalized for being new.** "no PR history" is a
  neutral classification, not a negative one.
- **Outcomes, not accusations.** Reputation labels describe what happened to
  past PRs ("mostly unmerged"), quote the numbers and threshold behind them,
  count only decided PRs in other people's repositories, and never comment on
  intent.

More in [docs/DESIGN.md](docs/DESIGN.md).

## Configuration

Per-repo policy in `triagekit.json` (root or `.github/`): thresholds, per-check
toggles, LLM defaults. The CLI reads it from the working directory, the Action
from the repository's default branch. Unknown keys are reported so typos
cannot silently disable checks. Full reference: [docs/USAGE.md](docs/USAGE.md).

## Roadmap

- Review-cycle depth (average rounds to merge) once GraphQL is added
- Optional Action step that posts the weekly digest to a pinned issue
- GraphQL client, so large repos need fewer REST calls

`--sarif` output for code-scanning and security dashboards has shipped
(`triagekit issues --repo o/r --sarif`).

## Development

```bash
pip install -e ".[test]"
python -m pytest                          # unit, integration and Action script tests
python -m pytest --cov                    # with coverage; fails below 80%
pip install ruff mypy && ruff check src tests && mypy
```

CI runs the suite with coverage on Python 3.9 to 3.15, ruff and mypy, a
package build with `twine check`, and the Action itself on a real runner
(without commenting).

Contributions are welcome - see [CONTRIBUTING.md](CONTRIBUTING.md) for setup
and ground rules, and [SECURITY.md](SECURITY.md) for how to report a problem
privately.

## License

MIT - see [LICENSE](LICENSE).
