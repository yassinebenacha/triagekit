# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting
on this repository ("Security" tab, "Report a vulnerability"), or contact the
maintainer through the address on their GitHub profile. Include the command you
ran, the version (`triagekit --version`), and what you observed.

Expect an answer within a week. This is a small project maintained in spare
time; there is no bug bounty.

## What this tool does with untrusted input

triagekit reads text that other people wrote: PR titles, PR bodies, diffs, issue
text, and usernames from the GitHub API. Treat all of it as hostile.

- **It never acts on GitHub.** The CLI and the Action only read the API and post
  or update one comment. Nothing is closed, labelled, assigned or edited.
- **The LLM review is an unverified opinion.** When `--llm` / `llm: "true"` is
  enabled, the PR title and body, the linked issue, the changed file names and
  an excerpt of the diff are sent to the configured OpenAI-compatible
  endpoint. A hostile PR can try to steer the verdict (prompt injection).
  Mitigations: rules go in a system message; everything someone else wrote is
  placed in blocks tagged with a random per-request id, which text inside
  cannot close, and declared to be data; each problem the model reports must
  name a file the PR changes, and any quote it gives must appear in that
  file's diff, or it is dropped and counted; output is reduced to single
  lines, and any field outside the expected schema is discarded. None of this
  makes injection impossible, so the result is labelled "unverified model
  opinion" and is never used to close, label or block anything: the blast
  radius is a misleading comment, not an action. Keep the feature off if that
  matters to you, or point it at a model you control.
- **A pull request cannot change the policy applied to it.** The Action reads
  `triagekit.json` from the repository's default branch through the API, never
  from the PR's head or the job's workspace, so a PR cannot switch a check off
  by editing the config in its own branch.
- **Keys stay in the environment.** `TRIAGEKIT_LLM_API_KEY` is read from the
  environment and is never written to logs, config files or output. The Action
  takes it as an input (`llm-api-key`).
- **Untrusted text cannot change the comment's structure.** Every field that
  came from someone else (titles, model output) is reduced to one printable
  line, with zero-width and bidirectional-override characters removed, and the
  report is posted inside code blocks whose fence is longer than any backtick
  run in the content. Inside a code block GitHub renders no links, images or
  @mentions.
- **Untrusted text cannot issue workflow commands.** When the report (or the
  traceback of a section that crashed) is echoed to the Actions log,
  `::stop-commands::` with a random token is in effect, so a PR title cannot be
  read as `::set-output::` or `::warning::`. Other log lines carry untrusted
  text only as one-line values after a fixed prefix.
- **A PR cannot suppress its own report by size.** However many references
  a PR breaks, the comment stays under GitHub's size limit.
- **No shell execution from data, no install at run time.** The Action's bash
  step passes inputs through environment variables and validates them; all
  logic runs in Python. Nothing is downloaded: the package runs from the
  Action's pinned source with `python3 -I`, which ignores the working
  directory and `PYTHON*` variables, so files in a checked-out workspace cannot
  replace triagekit's modules or the standard library. The Python package never
  shells out.
- **Only its own comment is updated.** The comment to update must start with
  the `<!-- triagekit -->` marker and be written by a bot account (or the
  token's own user); a marker pasted by someone else is ignored.
- **GitHub Enterprise Server.** The API base comes from `GITHUB_API_URL`, so a
  GHES token is only sent to the GHES instance.

## Rate limits and tokens

`GITHUB_TOKEN` (or the Action's `github-token`) needs read access to the repo,
plus `issues: write` and `pull-requests: write` for the commenting step. Nothing
here needs a personal token with broad scopes; a fine-grained token limited to
the repository you are triaging is the right choice.

## Supported versions

The latest release on `main`. Fixes are not backported to older tags.
