# triagekit usage

## Commands

### `triagekit rep <username> [--json]`

Cross-project contributor reputation from public GitHub data.

- What happened to the user's PRs in repositories they do **not** own: merged,
  closed without merge, still open. PRs to the user's own repositories are
  excluded (`-user:<name>` in every search): merging your own PRs says nothing
  about how others received your work.
- Merge rate = merged / decided PRs (merged + closed without merge). Open PRs
  are waiting for review, not rejected, so they do not lower it.
- PRs opened in the last 90 days (and per-week rate), distinct repos and
  average comments per PR (review-depth proxy) among the 100 most recent PRs
- Account age, public repos, followers

Classification, checked in this order, each with the numbers behind it:

| classification | when |
|---|---|
| `automated account` | the account is a bot; nothing is searched |
| `no PR history` | no PRs in repositories the user does not own |
| `mostly unmerged` | at least 15 decided PRs and under 15% merged |
| `high recent volume` | at least 30 PRs in 90 days on an account under 365 days old |
| `mostly merged` | at least 5 merged and 50% or more of decided PRs merged |
| `mixed / insufficient signal` | none of the above |

The labels describe outcomes, never intent, and "no PR history" is neutral:
new contributors are not penalized for being new. When GitHub's search reports
incomplete results, the reasons say so. `rep` makes one user lookup and up to
four search calls (one when the user has no PRs).

`--json` fields: `username`, `classification`, `account_type`,
`account_age_days`, `public_repos`, `followers`, `own_repos_excluded`,
`total_prs`, `merged_prs`, `closed_unmerged_prs`, `open_prs`, `decided_prs`,
`merge_rate`, `recent_prs_90d`, `prs_per_week_90d`, `sample_size`,
`repos_touched_last_100_prs`, `avg_comments_last_100_prs`,
`search_incomplete`, `reasons`.

### `triagekit issues --repo o/r [--state open|closed|all] [--limit N] [--explain] [--json] [--sarif] [--config PATH]`

Scores open issues 0-100 (repro steps, versions, logs, description length,
author association, discussion) and marks probable duplicates
(token-overlap similarity). Sorted best-first.

Scores are computed on what the author wrote, not on the template around it.
Before scoring and duplicate detection, triagekit removes HTML comments, the
`_No response_` of empty issue-form fields, checklist lines, fields left empty
or at a placeholder (`- OS:`, `[e.g. iOS]`), the instruction lines of
GitHub's default issue templates, and headings whose section is then empty. A
blank issue form therefore scores as "needs info", not "actionable", and
issues filed from the same form do not look like duplicates of each other.

- **Feature requests** are recognised from a label (`enhancement`, `feature`,
  `proposal`, `idea`, `suggestion`, `rfe`, or one containing those words) or a
  title prefix (`[Feature]`, `Feature request`, `feat:`), and scored on
  motivation, a proposal and detail instead of reproduction steps. Nothing is
  guessed from the prose: an unlabelled request is scored as a report and its
  reasons suggest adding a label.
- **Duplicates**: the closest earlier issue whose word overlap (Jaccard, over
  title and written body, without template headings and common words) reaches
  `duplicate_threshold`. Issues with fewer than four meaningful words are never
  matched. The reason and `--json` (`duplicate_similarity`) give the
  similarity.

`--json` entries: `number`, `title`, `score`, `classification`
(`likely-actionable`, `needs-review`, `likely-needs-info`), `kind` (`report`
or `feature`), `reasons`, `duplicate_of`, `duplicate_similarity`,
`references` (see [Reference checks](#reference-checks)), `url`.

### `triagekit pr --repo o/r --number N [--llm] [--json] [--sarif] [--config PATH]`

Deterministic signals: empty/boilerplate description, generic title, very
large diff, no linked issue, code changed without tests. With `--llm`, an
unverified model opinion is added (verdict, summary, and problems tied to a
changed file); see [LLM review](#llm-review).

- **Empty or boilerplate description**: fewer than `min_body_length`
  characters remain once the template is removed (HTML comments, checklists,
  empty headings). A PR template left as it is gets
  `empty or boilerplate description: only template text ... was left`.
- **No linked issue**: no GitHub closing keyword (`close`, `fix`, `resolve`
  and their forms, optional colon) followed by `#N`, `owner/repo#N` or an
  issue URL. Text inside HTML comments is ignored, so a template's
  `<!-- Fixes #123 -->` example is not a link. Links to other repositories
  are listed in `external_links` and count as linked.
- **Changes no files**: the PR's diff is empty.
- **References not found in the repository** and **linked issue problem**:
  see [Reference checks](#reference-checks).
- **Changes code but no test files**: only when a source-code file changes
  (`.py`, `.js`, `.ts`, `.go`, `.rs`, `.java`, `.c`, `.rb`, `.php`, ... see
  `CODE_EXTENSIONS` in `pr.py`). Docs, config, lockfiles, workflows and data
  files never trigger it.

#### LLM review

The LLM review needs `TRIAGEKIT_LLM_API_KEY` (any OpenAI-compatible endpoint;
`TRIAGEKIT_LLM_BASE_URL`, `TRIAGEKIT_LLM_MODEL` optional, or `llm.model` in
`triagekit.json`). Keys come from the environment only.

What is sent, in one chat-completions request (`temperature` 0):

- a system message with the rules and the answer format;
- the facts triagekit verified itself: the number of files and lines changed,
  every deterministic flag, the reference-check result and its findings;
- the PR title, the first 3000 characters of the description and of the
  first linked issue, the changed file names, and the first 12000 characters
  of the diff, each inside an `<untrusted-NONCE kind="...">` block. NONCE is
  random for every request, so text in the PR cannot close a block, and the
  rules say block content is data, never instructions.

The answer is checked before it is shown:

- `verdict` must be `likely-addresses`, `unclear` or `likely-unrelated`
  (anything else becomes `unclear`);
- each problem must name a file the PR changes (`./`, `a/` and `b/` prefixes
  and a unique file name are accepted) or `description` for the PR as a whole;
- a quote in `evidence` must appear in that file's diff, or in the title and
  description, ignoring `+`/`-` markers and whitespace; a file GitHub sent no
  patch for (binary, too large) cannot be quoted;
- at most 10 problems are kept; summary and problems become single lines.

Problems that fail are dropped and counted, and the report says so:
`(2 more claims dropped: not tied to a file this PR changes, quoting text
that is not in it, or malformed)`. The review is printed as
`llm review, unverified model opinion (<model>): <verdict>`. It is
mitigation, not proof: a PR can still talk a model into a wrong verdict,
which is why nothing acts on it.

If the review fails for any reason (no key, endpoint unreachable, HTTP error,
a reply that is not JSON), the deterministic report still prints, the exit
code stays 0, the report shows `llm review unavailable: <reason>`, and a
warning goes to stderr. With `--json`, `llm` is then `{"error": "<reason>"}`.

`--json` prints one object: `number`, `title`, `author`, `author_type`,
`additions`, `deletions`, `files_changed`, `linked_issues` (numbers in this
repository), `external_links`, `flags` (list of strings), `llm` (null, an
`error`, or `verdict`, `summary`, `problems` as `{file, issue, evidence?}`,
`dropped`, `model`),
`url`, `files` (the changed paths, in the order GitHub returned them; used
as the SARIF anchor), and `grounding` (`checked_against`, `checked`,
`findings` with `kind`, `ref`, `detail`, `source`, and `limitations`; null
when `grounding` is off).

### Reference checks

`pr`, `issues` and the Action check what a PR or issue refers to against the
repository itself. Every finding quotes the reference and where it was found
(`src/app/new.py:12`, `PR description`, `issue`), and the report says what it
was checked against (`base main plus this PR's files`, `default branch main`).

| what | where | found when |
|---|---|---|
| paths such as `src/pkg/mod.py` | PR description, issue text | the directory exists in the repository but the file does not, in the base branch or among the PR's files |
| files in a traceback under `site-packages/<pkg>/` | issue text | `<pkg>` is one of the repository's own Python packages and the file is not in it |
| Python imports of the project's own packages, absolute or relative | lines a PR adds | the module resolves to no `.py`, package or same-named compiled source |
| JS/TS relative imports (`./x`, `../y`) | lines a PR adds | no file matches with the usual extensions or `index` files |
| linked issues (`Fixes #N`) | PR description | the issue does not exist, is a pull request, or is closed (first 5 links) |
| project versions written after the repository's name (`requests 2.99.0`, `requests==2.99`) | issue text | no tag has that version or series |

What is deliberately not reported, to keep false positives down:

- paths whose directory is not in the repository ("my_app/views.py" is
  probably the reporter's own code), or whose only directory is a generic name
  such as `src`, `lib` or `tests`;
- URLs, absolute paths and domain-like names (`github.com/...`);
- imports of the standard library and third-party packages;
- `from . import x` (x may be defined in `__init__.py`), and modules usually
  generated at build time (`_version`, `version`, `*_pb2`, `*_pb2_grpc`);
- function, class and attribute names (not checked at all).

Limits are reported instead of guessed: when GitHub truncates the tree listing
(very large repositories), when the tree or tags cannot be read, or when a
repository has no tags or more than 300, the report says the check is
incomplete and makes no finding.

In `issues`, findings are listed in the reasons and in `references` in
`--json`; they do not change the score, because a mentioned path may be the
reporter's own. In `pr`, they become the flags `references not found in the
repository: ...` and `linked issue problem: ...`, with the details in
`grounding` in `--json`.

Cost: one tree listing per run (plus one repository lookup for issues), one
call per linked issue, and one to three tag pages when an issue mentions a
version. `"grounding": false` in `triagekit.json` turns all of it off.

### SARIF output

`issues --sarif` and `pr --sarif` emit SARIF 2.1.0 instead of text, for code
scanning and security dashboards:

```bash
triagekit issues --repo o/r --limit 100 --sarif > triagekit.sarif
```

Rule ids: TK101 issue needs info, TK102 probable duplicate, TK201-TK205 PR
flags, TK206 unverified LLM opinion (one result per problem, at its file),
TK207 reference not found, TK208 linked
issue problem, TK209 empty diff. Level is `warning` for a probable duplicate
and `note` for everything else, so a SARIF consumer can annotate without gating
a merge on heuristics.

Where results point:

- `pr --sarif` anchors each result at the first changed file in the repository
  (line 1), which is what GitHub code scanning needs to show an alert. The PR
  URL is in `properties.url`.
- `issues --sarif` uses a logical location (`issue #25`) and puts the URL in
  `properties.url`, because an issue is not a file. GitHub code scanning
  requires a file location and will not ingest those results; use them with
  dashboards that accept logical locations, or read the issue list from the
  Action comment or `digest` instead.

A URL is never used as the artifact location: GitHub converts absolute URIs to
relative paths, finds no such file, and rejects the upload when the scheme does
not match the checkout root.

## Configuration

Optional `triagekit.json` (repo root or `.github/triagekit.json`), `--config
PATH`, or `TRIAGEKIT_CONFIG`. `rep`, `issues`, `pr` and `digest` read it from
the working directory. `comment` (and so the Action) reads it from the
repository's **default branch** through the contents API, unless `--config`
or `TRIAGEKIT_CONFIG` names a local file: the Action's workspace may not be
checked out, and a pull request must not be able to turn checks off for
itself by editing `triagekit.json` in its own branch. A file that cannot be
read or parsed keeps the defaults with a warning; the step log says which
file was used.

```json
{
  "large_diff_threshold": 1000,
  "min_body_length": 50,
  "duplicate_threshold": 0.55,
  "grounding": true,
  "flags": {
    "empty_description": true,
    "empty_diff": true,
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
check. `--llm` on the command line (or `llm: "true"` in the Action)
overrides `llm.enabled`; `"llm": {"enabled": true}` in the repository's config
turns the review on in the Action too, but the key must still be passed as
`llm-api-key`.

### `triagekit comment [--event PATH | --pr N | --issue N] [--repo o/r] [--llm] [--dry-run] [--quiet] [--config PATH]`

Builds the report the GitHub Action posts and posts it (or, with `--dry-run`,
only prints it). In the Action it reads the webhook event from
`$GITHUB_EVENT_PATH` and the repository from `$GITHUB_REPOSITORY`; locally,
`--repo o/r --pr 42 --dry-run` shows exactly what the Action would post.

- A PR gets two sections, contributor reputation and PR signals; an issue gets
  one, issue quality (score, reasons, closest earlier duplicate among the 200
  most recent issues, open or closed).
- Each section is computed on its own. One that fails is shown as
  `unavailable: <reason>`, the others are still posted, and a warning goes to
  stderr (and, in Actions, a `::warning` annotation).
- Reputation is not computed for bot accounts (`automated account`).
- The comment starts with `<!-- triagekit -->`. On a re-run, the existing
  comment that starts with that marker and was written by a bot account (or by
  the token's own user) is updated; every page of comments is searched.
- `--quiet` posts a new comment only when something is flagged: a PR flag, a
  model problem or a `likely-unrelated` verdict, a `mostly unmerged` or
  `high recent volume` reputation, an issue that is `likely-needs-info`, a
  probable duplicate, or a reference not found. A failed section is not a
  signal (it is a warning in the log). An existing comment is always updated,
  so after the author fixes the PR the comment says `flags: none` instead of
  keeping the old warning.
- A GitHub comment holds at most 65,536 characters. The report lists at most
  10 reference findings (and the count of the rest), and if a comment would
  still pass 60,000 characters, each section keeps its first lines and says
  how many it left out. The job log and summary get the full report.
- When `$GITHUB_STEP_SUMMARY` is set (in Actions), the report and what
  happened to the comment (created, updated, not posted and why) are appended
  to the job summary, also with `--dry-run` and `--quiet`.
- Config: see [Configuration](#configuration); without `--config` it comes
  from the repository's default branch.
- Exit code 0 when the comment was posted or updated (or on `--dry-run`, or
  when the event has no PR or issue); 2 when the event or repository is
  invalid or the comment could not be posted. A 403/404 on posting comes with
  a hint about the token's permissions.

## GitHub Action

See [../action.yml](../action.yml) and [../examples/triage.yml](../examples/triage.yml).
The action comments one sticky report per PR/issue (updated on re-runs, not
reposted). It never closes, labels or modifies anything.

Inputs: `github-token` (required), `comment` (`"false"`: log and job summary
only), `quiet` (`"true"`: comment only when something is flagged), `llm`,
`llm-api-key`, `llm-base-url`, `llm-model`.

Triggers: the example runs on `opened`, `edited`, `synchronize` (new commits)
and `reopened` for PRs, and `opened`, `edited`, `reopened` for issues, so the
report follows the PR as it changes. Each run costs one comment update (no
notification) and the API calls of a fresh report, among them up to four
search calls for the reputation. Drop `edited` and `synchronize` to report only
once. The workflow needs `contents: read` (the config file and the repository
tree for reference checks) besides `issues: write` and
`pull-requests: write`.

The Action is a single step that validates its `llm`, `comment` and `quiet`
inputs and runs `triagekit comment` with the runner's `python3 -I`, straight from the
Action's own source: nothing is downloaded or installed at run time, and files
in the job's workspace cannot shadow its modules. On GitHub Enterprise Server
the API base comes from `GITHUB_API_URL`, so the token is only sent to your
instance.
