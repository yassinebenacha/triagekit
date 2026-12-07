# triagekit usage

## Commands

### `triagekit rep <username> [--json] [--config PATH]`

Cross-project contributor reputation from public GitHub data.

- PRs merged / opened (merge rate) and distinct repos touched, from the last 100 PRs
- PRs opened in the last 90 days (and per-week rate)
- Average comments per PR (review-depth proxy)
- Account age, public repos, followers
- Classification: `established contributor`, `mass-submission pattern`,
  `high-volume new account`, `mixed / insufficient signal`, `no PR history`

Every classification lists its reasons. "no PR history" is neutral: new
contributors are not penalized for being new.

### `triagekit issues --repo o/r [--state open|closed|all] [--limit N] [--explain] [--json] [--config PATH]`

Scores open issues 0-100 (repro steps, versions, logs, description length,
author association, discussion) and marks probable duplicates
(token-overlap similarity). Sorted best-first.

### `triagekit pr --repo o/r --number N [--llm] [--json] [--config PATH]`

Deterministic signals: empty/boilerplate description, generic title, very
large diff, no linked issue, code changed without tests. With `--llm`, an
advisory model review is added (verdict + specific problems + summary).

The LLM review needs `TRIAGEKIT_LLM_API_KEY` (any OpenAI-compatible endpoint;
`TRIAGEKIT_LLM_BASE_URL`, `TRIAGEKIT_LLM_MODEL` optional). If the call fails,
the deterministic report still prints. Keys come from the environment only.

## Configuration

Optional `triagekit.json` (repo root or `.github/triagekit.json`), `--config
PATH`, or `TRIAGEKIT_CONFIG`:

```json
{
  "large_diff_threshold": 1000,
  "min_body_length": 50,
  "duplicate_threshold": 0.55,
  "flags": {
    "empty_description": true,
    "generic_title": true,
    "large_diff": true,
    "no_linked_issue": true,
    "no_tests": true
  },
  "llm": {
    "enabled": false,
    "model": null
  }
}
```

Unknown keys are reported on stderr, so a typo cannot silently disable a
check. `--llm` on the command line overrides `llm.enabled`.

## GitHub Action

See [../action.yml](../action.yml) and [../examples/triage.yml](../examples/triage.yml).
The action comments one sticky report per PR/issue (updated on re-runs, not
reposted). It never closes, labels or modifies anything.
