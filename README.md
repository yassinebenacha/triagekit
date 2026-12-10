# triagekit

**Triage tools for maintainers drowning in issues and AI-slop PRs.**

Open-source maintainers are being flooded. curl's maintainer Daniel Stenberg
wrote that about 20% of the security reports submitted to curl in 2025 were AI
slop, with only about 5% genuine vulnerabilities
([daniel.haxx.se](https://daniel.haxx.se/blog/2025/07/14/death-by-a-thousand-slops/));
Godot and the Vue ecosystem report the same about PRs (see
[docs/VALIDATION.md](docs/VALIDATION.md) for the research). triagekit
gives maintainers the two signals they asked for:

1. **`triagekit rep <user>`** — cross-project contributor reputation from
   public GitHub data: merge rate across every public repo, PR volume in the
   last 90 days, distinct repos touched, review-depth proxy (avg comments per
   PR), account age. "47 PRs across 30 repos, 3% merged" vs "12 merged PRs"
   at a glance.
2. **`triagekit issues --repo owner/name`** — quality scores for open issues
   (repro steps? versions? logs?) plus duplicate detection, so the actionable
   reports float to the top.
3. **`triagekit pr --repo owner/name --number N`** — deterministic PR signals
   (empty description, giant diff, no tests, generic title, no linked issue)
   plus an **optional advisory LLM review** that judges whether the diff
   plausibly does what the PR claims and flags references to functions that
   don't appear to exist.
4. **`triagekit digest --repo owner/name [--since 7d]`** — a markdown digest of
   the whole queue: counts by classification, most actionable reports, likely
   needs-info, probable duplicates. Built for weekly maintainer sweeps.

Python 3.9+, standard library only, MIT licensed. The core is deterministic
and free; the LLM review is opt-in and works with any OpenAI-compatible
endpoint (keys from environment variables only).

## Install

```bash
pip install .          # from this repo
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
triagekit pr --repo owner/name --number 42 --llm   # advisory LLM review
```

For `--llm`:

```bash
export TRIAGEKIT_LLM_API_KEY=...                              # any OpenAI-compatible provider
export TRIAGEKIT_LLM_BASE_URL=https://api.openai.com/v1       # optional
export TRIAGEKIT_LLM_MODEL=gpt-4o-mini                        # optional
```

If the LLM call fails, triagekit reports the deterministic signals alone.

`rep` example output:

```
torvalds: established contributor
  PRs: 73/87 merged (84%), 4 repos in last 100 PRs, 2 PRs in last 90 days
  account: 5572 days old, 13 public repos, 334070 followers
```

`issues` example output:

```
score       #  class               title
   95       12  likely-actionable   Crash on startup with config file
   20       15  likely-needs-info   it broke (dup of #12)
```

## As a GitHub Action

triagekit ships as a composite Action that comments a triage report on every
new PR and issue (contributor reputation + PR signals, LLM review optional):

```yaml
# .github/workflows/triage.yml
name: triagekit
on:
  pull_request_target:
    types: [opened]
  issues:
    types: [opened]
permissions:
  pull-requests: write
  issues: write
jobs:
  triage:
    runs-on: ubuntu-latest
    steps:
      - uses: yassinebenacha/triagekit@443250f6114fe752a47dce1d813b867dbaa7781c
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
          llm: "false"   # set "true" + llm-api-key: ${{ secrets.TRIAGEKIT_LLM_API_KEY }} for the LLM review
```

Full example in [examples/triage.yml](examples/triage.yml). The comment is
sticky: re-runs update it instead of reposting. triagekit comments; it never
closes, labels or modifies anything.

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

More in [docs/DESIGN.md](docs/DESIGN.md).

## Configuration

Per-repo policy in `triagekit.json` (root or `.github/`): thresholds, per-check
toggles, LLM defaults. Unknown keys are reported so typos cannot silently
disable checks. Full reference: [docs/USAGE.md](docs/USAGE.md).

## Roadmap

- Review-cycle depth (average rounds to merge) once GraphQL is added
- Optional Action step that posts the weekly digest to a pinned issue
- GraphQL client, so large repos need fewer REST calls

`--sarif` output for code-scanning and security dashboards has shipped
(`triagekit issues --repo o/r --sarif`).

## Development

```bash
pip install pytest
PYTHONPATH=src python -m pytest        # 49 tests
```

Contributions are welcome - see [CONTRIBUTING.md](CONTRIBUTING.md) for setup
and ground rules, and [SECURITY.md](SECURITY.md) for how to report a problem
privately.

## License

MIT - see [LICENSE](LICENSE).
