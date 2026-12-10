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
- **The LLM review is advisory.** When `--llm` / `llm: "true"` is enabled, the
  PR body, the linked issue and an excerpt of the diff are sent to the
  configured OpenAI-compatible endpoint. A hostile diff can try to steer that
  verdict (prompt injection). The result is shown to the maintainer as advice
  and is never used to close or block anything, so the blast radius is a
  misleading comment, not an action. Keep the feature off if that matters to
  you, or point it at a model you control.
- **Keys stay in the environment.** `TRIAGEKIT_LLM_API_KEY` is read from the
  environment and is never written to logs, config files or output. The Action
  takes it as an input (`llm-api-key`).
- **No shell execution from data.** The Action's bash step quotes its variables
  and reads the PR/issue number with `jq`; the Python package never shells out.

## Rate limits and tokens

`GITHUB_TOKEN` (or the Action's `github-token`) needs read access to the repo,
plus `issues: write` and `pull-requests: write` for the commenting step. Nothing
here needs a personal token with broad scopes; a fine-grained token limited to
the repository you are triaging is the right choice.

## Supported versions

The latest release on `main`. Fixes are not backported to older tags.
