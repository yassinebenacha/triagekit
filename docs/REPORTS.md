# How to read a triagekit report

triagekit's report gives signals, not verdicts. Every line is either a
measurement with the numbers behind it, a fact checked against the
repository, or (with the LLM review on) a model's opinion that says it is one.
triagekit never closes, labels or edits anything. What happens next is up to
the maintainer.

This page explains each part of the report, what it does not mean, and the
cases where it is known to be wrong. If you are a contributor and triagekit
commented on your PR or issue, the same applies to you: the report says what
it measured, not what you meant.

## Contributor reputation (PRs only)

```text
dev: mostly unmerged
  PRs in repositories they do not own: 1 merged, 32 closed without merge, 18 open
  14 repositories in the last 51 PRs, 2 PRs in the last 90 days, 1.2 comments per PR on average
  account: 232 days old, 26 public repos, 3 followers
  - 1 of 33 decided PRs merged (3%): below 15% with at least 15 decided PRs
```

It counts pull requests the author opened in other people's repositories,
using GitHub search. PRs to their own repositories are left out. Open PRs
count as neither success nor failure.

| label | when |
|---|---|
| `automated account` | the account is a bot or app; nothing else is computed |
| `no PR history` | no PRs found in other people's repositories; neutral, many good contributors start here |
| `mostly unmerged` | at least 15 decided (merged or closed) PRs, and under 15% of them merged |
| `high recent volume` | at least 30 PRs in the last 90 days from an account under a year old |
| `mostly merged` | at least 5 merged PRs and at least half of the decided ones merged |
| `mixed / insufficient signal` | anything else |

Known limits:

- **Closed is not rejected.** A PR closed without merge may have been
  superseded, merged by hand (squashed or cherry-picked into another commit),
  or closed by a stale bot. Some projects never press "merge" at all. A
  contributor to such projects can look `mostly unmerged` and be very welcome.
- **Search only sees public repositories**, and GitHub search counts can be
  approximate for very active accounts (the report says when GitHub flagged
  results as incomplete).
- **Organization repositories count as "other people's"**, even when the
  author works there.
- **It says nothing about this PR.** A contributor with a poor record can send
  an excellent PR, and the other way round.

## PR signals

| flag | what it measured |
|---|---|
| `empty or boilerplate description` | fewer than 50 characters (configurable) left once the PR template is removed |
| `changes no files: the PR has an empty diff` | GitHub reports no changed files |
| `generic title says nothing about the change` | the whole title is a word like "update" or "fix" |
| `very large diff (+N/-M): costly to review` | more than 1000 changed lines (configurable) |
| `no linked issue (no 'fixes #N')` | no closing keyword followed by an issue reference |
| `changes code but no test files` | a source-code file changed and no test file did |
| `references not found in the repository: ...` | see [reference checks](#reference-checks) |
| `linked issue problem: ...` | the linked issue does not exist, is a PR, or is closed |

Known false positives:

- **No linked issue** on small fixes (typos, docs) where an issue would be
  overhead, and on PRs that link an issue without a closing keyword ("see
  #12", "part of #12"). Turn the check off with `"no_linked_issue": false` if
  your project does not ask for issues first.
- **No test files** when tests live outside the usual places (not in a
  `test`/`tests`/`__tests__` directory and not named like `test_*.py`,
  `*_test.go`, `*.test.js`, `*.spec.ts`), for refactors that existing tests
  cover, and for code that is hard to test (build scripts, UI glue).
- **Very large diff** for generated or vendored files and lockfiles: the
  count includes every changed line.
- **Generic title** is only raised when the whole title is one of those words,
  so "fix: handle empty input" is fine.
- **Boilerplate description** for a PR whose template is the whole point
  (a release PR, a dependency bump). Bots are usually better skipped in the
  workflow (`if: github.actor != 'dependabot[bot]'`).

## Reference checks

```text
references not found (checked against base main plus this PR's files):
  - src/app/new.py:12: imports `app.magic`, which is not a module in the repository
  - PR description: links #99, which does not exist
```

These are facts, looked up in the repository: a path, an imported module of
the project's own packages, a linked issue, or a project version in an issue.
Each finding says where the reference was found and what it was checked
against. When the check could not be completed (a very large repository whose
file list GitHub truncates, no tags), the report says `reference check
incomplete` and claims nothing.

Known false positives:

- **Files generated at build time** that are not in the repository (a module
  written by a build step, a compiled extension with an unusual name). Common
  cases (`_version.py`, `*_pb2.py`) are skipped.
- **A path in an issue that belongs to the reporter's own project**, when
  its directory happens to share a name with one of yours. That is why
  findings in issues do not change the issue's score.
- **A version that was never tagged**, such as a release made from a branch,
  or tags without the version number in them.
- **Unusual layouts.** The project's Python packages are looked for at the
  repository root and under `src/`. A package elsewhere (a monorepo's
  `packages/foo/src/foo`) is treated as third-party and not checked at all;
  a top-level directory that shares its name with an imported package without
  being it can produce a wrong finding.

## LLM review (optional)

```text
llm review, unverified model opinion (gpt-4o-mini): likely-unrelated
  The diff only renames variables; the linked issue asks for retry support.
  - src/client.py: adds no retry logic (quote: "self._timeout = timeout")
  (1 more claim dropped: not tied to a file this PR changes, quoting text that is not in it, or malformed)
```

A model's opinion on whether the diff plausibly does what the PR claims.
triagekit checks that each problem names a file the PR changes and that any
quote is really in that file's diff, and drops the claims that fail. It cannot
check whether the opinion itself is right. The model sees an excerpt of the
diff (12000 characters), not the repository, so it can miss context, and a PR
can contain text written to sway it. Read it as a second pair of eyes.

## Issue quality (issues only)

```text
#12 score 25/100 (likely-needs-info)
- very little written beyond the issue template, likely needs info
```

The score is measured on what the reporter wrote, after the issue template
(headings, comments, checkboxes, placeholders, `_No response_`) is removed.

- Bug reports gain points for reproduction steps, version or environment
  details, logs or code blocks, and length; feature requests (by label, or by
  a `[Feature]` / `feat:` title prefix) for motivation, a proposal and detail.
- A maintainer, member or collaborator author and an active discussion add a
  little; a very short description takes points away.
- 70 and above is `likely-actionable`, 40 to 69 `needs-review`, below 40
  `likely-needs-info`.
- `probable duplicate of #N (similarity 0.62)`: the title and text share most
  of their meaningful words with an earlier issue (open or closed, among the
  200 most recent).

Known false positives:

- **A clear one-line report** ("`pip install foo==2.0` fails on Python 3.13
  with ImportError: bar") can score low because it is short.
- **Feature requests without a label or title prefix** are scored as bug
  reports, and score low for having no reproduction steps; the reasons say so
  and suggest labelling them.
- **Duplicates** among issues that share vocabulary but not cause (two
  different crashes in the same function). The similarity is shown so you can
  judge; tune `duplicate_threshold` if it is too eager for your project.
- **Non-English reports**: the patterns look for English words ("steps to
  reproduce", "version", "expected").

## When a section says `unavailable`

```text
unavailable: GET /search/issues -> HTTP 403: API rate limit exceeded (rate limited, gave up after retries)
```

That part of the report could not be computed (a rate limit, a permission, a
GitHub outage). The other sections are still correct. Re-run the job later,
or check the token's permissions if it says 403 or 404.

## Reporting a wrong result

A false positive is a bug. Open an issue with the report line, the PR or issue
it was about (if public), and what you expected. Turning a check off for your
repository is always possible in `triagekit.json` (see
[USAGE.md](USAGE.md#configuration)).
