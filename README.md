# triagekit

**Triage tools for maintainers drowning in issues and AI-slop PRs.**

Open-source maintainers are being flooded: curl reports ~20% of 2025 bug
reports were AI-generated slop, Godot and the Vue ecosystem say the same about
PRs (see [docs/VALIDATION.md](docs/VALIDATION.md) for the research). triagekit
gives maintainers the two signals they asked for:

1. **`triagekit rep <user>`** — cross-project contributor reputation from
   public GitHub data: merge rate across every public repo, PR volume in the
   last 90 days, distinct repos touched, account age. "47 PRs across 30 repos,
   3% merged" vs "12 merged PRs" at a glance.
2. **`triagekit issues --repo owner/name`** — quality scores for open issues
   (repro steps? versions? logs?) plus duplicate detection, so the actionable
   reports float to the top.

Python 3.9+, standard library only, MIT licensed. No LLM required for v0;
semantic LLM checks are planned (any OpenAI-compatible endpoint, keys from
environment variables only).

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
```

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

## In CI (comment triage results on new PRs)

```yaml
name: triage
on:
  pull_request_target:
    types: [opened]
permissions:
  pull-requests: write
jobs:
  reputation:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install .
      - name: Contributor reputation
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          USER: ${{ github.event.pull_request.user.login }}
        run: triagekit rep "$USER" --json > rep.json && triagekit rep "$USER"
```

(Auto-commenting and auto-labeling come with the Action packaging on the
roadmap; triagekit itself never closes anything - maintainers decide.)

## Design principles

- **Transparent heuristics.** Every score lists its reasons. No black boxes.
- **Reputation, not detection.** "AI detection" is a losing game; outcomes
  (merge rate, review cycles) are not.
- **Advise, never act.** triagekit reports; it does not close issues or PRs.
- **New contributors are not penalized for being new.** "no PR history" is a
  neutral classification, not a negative one.

## Roadmap

- Semantic PR check with an LLM (does the diff reference real functions, does
  it address the linked issue) — provider-agnostic, opt-in
- GitHub Action packaging (auto-comment reputation + issue scores)
- Review-cycle depth (average rounds to merge) once GraphQL is added
- Config file for per-repo policy and thresholds

## Development

```bash
pip install pytest
PYTHONPATH=src python -m pytest        # 13 tests
```

## License

MIT — see [LICENSE](LICENSE).
