# Changelog

## Unreleased

Repository and CI housekeeping. No change to the package or the Action's behaviour.

### Added

- Coverage in CI: every job in the Python 3.9-3.13 matrix runs `pytest --cov`
  and fails below 80%. The 3.12 job uploads the report to Codecov for the
  README badge.
- README badges for CI, coverage, PyPI version, Python versions and the MIT
  license, and a Documentation section linking `docs/USAGE.md`,
  `docs/DESIGN.md`, `docs/VALIDATION.md` and this changelog.
- Issue forms for bug reports and feature requests, a contact link to
  `SECURITY.md`, and a pull request template.
- `pytest-cov` in the `test` extra and coverage settings in `pyproject.toml`.

### Notes

- `action.yml` already carries the Marketplace `branding` block (icon
  `check-circle`, color `green`) in the 0.5.1 release, so the Action can be
  listed on GitHub Marketplace from a release.

## 0.5.1 - 2026-12-10

Packaging release: the code is identical to 0.5.0. This is the version prepared
for PyPI.

### Changed

- `[project.urls]`: homepage, repository, issues and changelog.
- Classifiers for Python 3.9 through 3.13, matching the versions the suite is
  run on.
- `license = "MIT"` with `license-files = ["LICENSE"]` (PEP 639) instead of the
  deprecated `license = {text = "MIT"}` table. That metadata needs a recent
  hatchling, so the build requirement is `hatchling>=1.27`.
- README install line is `pip install triagekit`.

## 0.5.0 - 2026-12-10

The commit the README pins contains everything in this section.
Nothing was published to PyPI under 0.5.0.

### Added

- `--sarif` output for `issues` and `pr`: SARIF 2.1.0 for code-scanning and
  security dashboards. Rule ids TK101/TK102 (issue needs info, probable
  duplicate) and TK201-TK206 (PR flags, advisory LLM concern).
- Action inputs `llm-api-key`, `llm-base-url`, `llm-model`. A composite action
  cannot read repository secrets from `env`, so the documented `llm: "true"`
  used to run without the key and silently skip the review.
- `CONTRIBUTING.md`, `SECURITY.md`, and this changelog.

### Fixed

- SARIF locations: a PR result is now anchored at the first changed file
  (repo-relative, line 1) so GitHub code scanning can map the alert, and an
  issue result uses a logical location plus the URL in `properties`, because an
  issue is not a file. A URL in `artifactLocation.uri` was converted to a
  relative path by code scanning, matched no file, and could reject the upload.
- The README and example workflow pin the action to a commit SHA instead of
  `@main`, with the reason: `pull_request_target` runs with your write token on
  unreviewed PRs, so a branch or tag that can move is a supply-chain risk.
- The SARIF anchor prefers a source file over a README, and percent-encodes the
  path (`src/my file.py` becomes `src/my%20file.py`), so the location is a valid
  URI that code scanning can match.
- Test-file detection matched any filename containing "test", so
  `latest_contest.py` or `attestation.py` counted as tests and suppressed the
  "code changed without tests" flag. Now matched by path segment and naming
  convention.
- Config values are type-checked: `"large_diff_threshold": "1000"` used to
  crash mid-run with a traceback; wrong types now warn and keep the default.
  Flags must be real booleans, `llm.model` a string, `duplicate_threshold`
  within 0..1.
- Rate limits are retried using `Retry-After` or `X-RateLimit-Reset` (up to two
  retries, 60s cap), and the error says when it gave up on a rate limit.
- `issues --limit N` under-delivered when the repo had many PRs: paging stopped
  at the first short page instead of counting filtered issues.
- Duplicate detection kept the first earlier issue above the threshold instead
  of the closest match, so a weak match to #3 could beat a near-identical #40.
- `llm.model` from `triagekit.json` is passed to the review call instead of
  being written into `os.environ` for the rest of the process.
- `urllib.error` is imported explicitly rather than relying on
  `urllib.request` having imported it.

### Docs

- README attributes the curl figure to Daniel Stenberg's own post, and says
  security reports rather than bug reports, which is what curl measured.
- `docs/VALIDATION.md` is retitled as a dated research note instead of an
  internal "project validation, private until approved" page.

## 0.4.0

- `digest` command with `--since` filter, batch issue digests.

## 0.3.0

- Policy config via `triagekit.json` (unknown keys warn), review-depth signals
  in `rep`, PR files pagination, sticky Action comments, USAGE/DESIGN docs.

## 0.2.0

- `pr` triage (deterministic signals + advisory LLM review), composite GitHub
  Action.

## 0.1.0

- Initial: `rep` and `issues`.
