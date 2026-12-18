# Changelog

## Unreleased

### Fixed

- A failed LLM review no longer destroys the report. A missing key, an
  unreachable or invalid endpoint, an HTTP error or a reply that is not JSON
  used to exit with code 2 or a traceback and print nothing; now the
  deterministic report prints, exit code is 0, the report says
  `llm review unavailable: <reason>`, a warning goes to stderr, and `--json`
  carries `"llm": {"error": "<reason>"}`. This is what the docs already promised.
- `pr --llm` no longer aborts when the PR links an issue that does not exist
  (`fixes #99999`): the review runs and is told the issue could not be fetched.
- Network errors, timeouts, dropped connections and non-JSON responses from the
  GitHub API are reported as `error: ...` with exit code 2 instead of a
  traceback.
- Model output (summary and problems) is reduced to single printable lines with
  length caps before it is printed, posted or written to JSON/SARIF. A prompt
  injection could previously make the model emit a line of backticks that
  closed the Action comment's code block and posted arbitrary Markdown under
  the bot's name. Zero-width and bidirectional-override characters are removed.
- An API key echoed back in an LLM provider's error message is redacted.
- A `triagekit.json` that is not a JSON object, or whose `flags`/`llm` is not
  an object, warns and keeps the defaults instead of crashing.
- `problems` returned by the model as a string is ignored instead of being
  split into one "problem" per character.

- The Action no longer fails without a comment when one part of the report
  fails (a rate limit used to abort the step under `set -e`), and no longer
  posts an empty report when the issue scoring failed (a failure piped into
  `jq` was swallowed). Each section now fails on its own and says why.
- The Action's sticky comment is found across every page of comments (it used
  to read only the first 100), and only a comment that starts with the marker
  and was written by a bot account (or the token's own user) is updated.
- On GitHub Enterprise Server the API base comes from `GITHUB_API_URL`; the
  token used to be sent to api.github.com.
- A transient 502/503/504 from the GitHub API is retried once after 2 seconds.
- Issue scoring and duplicate detection ignore the issue template. A blank
  issue form scored 70, "likely-actionable", because its own headings say
  "Steps to reproduce" and "Version"; it now scores "likely-needs-info". Three
  unrelated issues filed from the same form were all marked duplicates of each
  other; they no longer are. HTML comments, `_No response_`, checklists,
  empty or placeholder fields, GitHub's default template instructions and
  empty headings are removed first.
- "Mentions version" no longer matches words that merely contain "version"
  ("conversion") or a number at the start of a line ("1.5 seconds").
- Duplicate detection ignores common words and needs at least four meaningful
  words, so "it broke" and "it broke again" are no longer duplicates.
- A PR that leaves its template untouched is flagged as boilerplate (it used
  to pass because the template is long), and the template's
  `<!-- Fixes #123 -->` example no longer counts as a linked issue.
- "Changes code but no test files" only fires for source-code files: a README
  typo fix, a lockfile bump or a workflow change no longer triggers it.
- Linked issues also accept `Fixes: #12`, `owner/repo#12` and issue URLs.
- Issue titles in `digest` output are Markdown code spans, so a title cannot
  inject links, images or @mentions when the digest is posted.
- A report always fits in a GitHub comment. A PR adding hundreds of
  unresolvable imports produced a 99,000-character comment, which GitHub
  refuses (limit 65,536), so the PR kept itself from being triaged. The report
  now lists 10 reference findings and the count of the rest (all are in
  `--json`), issue reasons list 5, and a comment past 60,000 characters keeps
  each section's first lines and says how many it left out. The job log and
  summary keep the full report.
- When a section crashes inside Actions, its traceback is printed with
  workflow commands switched off, like the report itself.

### Changed (breaking)

- Reputation is fairer and its labels are neutral. The merge rate is now
  merged / decided PRs (merged + closed without merge): open PRs used to count
  as failures, so a contributor with many PRs awaiting review could be labelled
  a "mass-submission pattern" in a public comment. PRs to repositories the user
  owns are excluded, since they were trivially gameable. Bots are reported as
  `automated account`. Classifications are renamed to describe outcomes:
  `established contributor` -> `mostly merged`, `mass-submission pattern` ->
  `mostly unmerged`, `high-volume new account` -> `high recent volume`, plus
  `automated account`. Reasons quote the numbers and threshold behind the
  label; "classic spray pattern" and "history suggests good-faith contributor"
  are gone. `rep --json` adds `closed_unmerged_prs`, `open_prs`,
  `decided_prs`, `own_repos_excluded`, `account_type`, `sample_size`,
  `search_incomplete`. A user with no PRs costs one search call instead of four.
- The LLM review is checked against the PR and labelled as an unverified
  model opinion. Each problem is now an object `{"file", "issue", "evidence"}`
  instead of a string (`llm.problems` in `pr --json`), and must name a file
  the PR changes or `description`; a quote given as evidence must appear in
  that file's diff (or the title and description). Problems that fail are
  dropped and counted in the new `llm.dropped`, and the report says how many.
  SARIF TK206 now has one result per problem, anchored at its file.

### Changed

- `triagekit comment` (the Action) reads `triagekit.json` or
  `.github/triagekit.json` from the repository's default branch through the
  API, unless `--config` or `TRIAGEKIT_CONFIG` names a local file. It used to
  read the job's working directory, which is empty unless the workflow checks
  something out, and which a workflow checking out a PR's head would let the
  PR control. A config that cannot be read keeps the defaults with a warning.
- The LLM prompt separates rules from data. The rules go in a system message;
  the title, description, linked issue, file names and diff go in
  `<untrusted-NONCE>` blocks with a random id per call, which text inside
  cannot close, and are declared to be data, not instructions. The model also
  gets the facts triagekit verified (deterministic flags, reference checks) as
  reliable context, and is told not to claim that something does not exist
  unless a fact says so: the old prompt asked it to look for references that
  "do not appear to exist", which it cannot know from a diff excerpt.

- The Action's logic moved from shell and `jq` in `action.yml` to the new,
  tested `triagekit comment` command. The Action no longer runs
  `pip install`, which downloaded the build backend from PyPI inside a job
  holding a write token; it runs the package from its own pinned source with
  `python3 -I`. It validates its `llm` and `comment` inputs.
- When echoing the report to the Actions log, workflow commands are disabled
  around it (`::stop-commands::`), and a failed section becomes a `::warning`
  annotation.
- The Action skips reputation for bot accounts (`automated account`) and runs
  issue triage on the one new issue instead of scoring 200 issues and
  filtering them with `jq`.
- `issues --json` entries have `duplicate_similarity` and `kind`, and the
  duplicate reason says how similar the match is. `pr --json` has
  `author_type` and `external_links`.
- Feature requests (recognised by label or title prefix) are scored on
  motivation, a proposal and detail instead of reproduction steps.
- `--repo` is validated as `owner/name`.
- The LLM request identifies itself as `triagekit/<version>` instead of
  `curl/8`.
- `rep --config` is hidden from `--help` and prints a warning: `rep` has no
  configurable policy, so the flag never did anything. It is still accepted.

### Added

- `docs/REPORTS.md`: how to read each part of a report, what it does not
  mean, and the known false positives; the comment's footer links to it.
- CI: ruff and mypy (settings in `pyproject.toml`), a package build with
  `twine check --strict` and a clean wheel install, Python 3.14 and 3.15 in
  the test matrix, and a job that runs the Action itself on a real runner
  without commenting. Every action in `ci.yml` is pinned to a commit SHA.
- `python -m triagekit` works like the `triagekit` command.
- `quiet` Action input (`comment --quiet`): post a comment only when a
  section flagged something. An existing comment is still updated, so a
  warning the author has since fixed is replaced by the clean report.
- The Action writes the report, and whether the comment was created, updated
  or not posted (and why), to the job summary.
- The example and dogfooding workflows also run on `edited`, `synchronize`
  and `reopened`, updating the comment as the PR or issue changes, and ask for
  `contents: read`, which the config file and the reference checks need in
  private repositories.
- Reference checks against the repository (`grounding.py`), in `pr`,
  `issues` and the Action, on by default (`"grounding": false` turns them
  off). Paths mentioned in a PR or issue, files in a traceback inside the
  project's own package, Python and JS/TS imports added by a PR, linked issues
  (missing, a PR, or closed) and project versions cited in an issue (against
  tags) are looked up in the repository. Each finding quotes the reference and
  where it was found (`src/app/new.py:12`); limits such as a truncated tree are
  reported, never guessed. In `pr` they become the flags
  `references not found in the repository` (SARIF TK207) and
  `linked issue problem` (TK208); in `issues` they are reasons that do not
  change the score. One tree call per run.
- `changes no files: the PR has an empty diff` flag (`flags.empty_diff`,
  SARIF TK209), found on a real PR titled "fix: 7 security/quality issues"
  that changed nothing.
- `triagekit comment`: builds and posts (or, with `--dry-run`, prints) the
  Action's report for a PR or issue, from a webhook event or `--pr`/`--issue`.
- `.github/workflows/triage.yml`: triagekit triages its own PRs and issues with
  the Action from the base branch.
- Tests that run the real `action.yml` script with bash against a fake GitHub
  API on localhost: comment creation, update across pages, issue comments,
  failed sections, permission errors, invalid inputs, workspace shadowing.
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
