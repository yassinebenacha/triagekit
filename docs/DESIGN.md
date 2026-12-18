# triagekit design principles

1. **Transparent heuristics.** Every score and classification lists its
   reasons. A maintainer should always see *why* something was flagged.
2. **Reputation and facts, not detection.** AI-generated-code detection is
   unreliable and adversarial. Outcomes are not: merge rate, review
   engagement, volume across repos. Neither are references: whether a cited
   file, imported module, linked issue or version exists in the repository
   can be looked up, and better prose cannot fake it. When a check cannot be
   completed (a truncated tree, no tags), the report says so instead of
   guessing.
3. **Advise, never act.** triagekit reports and comments. It never closes,
   labels, edits or blocks anything. Maintainers decide.
4. **New contributors are neutral, and nobody is accused.** "no PR history" is
   a fact, not a strike. Reputation counts only decided PRs in repositories the
   user does not own, labels describe outcomes ("mostly unmerged") with the
   numbers and threshold behind them, and no wording judges intent: the report
   lands in a public comment on the contributor's own PR.
5. **Deterministic core, optional LLM.** Everything works offline of any AI
   provider; the LLM review is opt-in, provider-agnostic, and its failure
   degrades gracefully to the deterministic report. The model gets verified
   facts as context and the PR's text as delimited data, and its answer is
   checked against the PR (each problem names a changed file; quotes must be
   in the diff) before it is shown, labelled as an unverified opinion. What a
   model cannot know from a diff excerpt, such as whether a function exists,
   is left to the deterministic reference checks.
6. **No secrets anywhere but the environment.** `GITHUB_TOKEN`,
   `TRIAGEKIT_LLM_API_KEY` come from env vars. Config files never carry keys.
7. **stdlib only.** The package has zero dependencies. The Action needs only
   bash and `python3` 3.9+, both present on GitHub-hosted runners, and installs
   nothing at run time: a job holding a write token never downloads code.
8. **Logic in tested Python, not in YAML.** The Action's shell step only
   validates inputs and calls `triagekit comment`; event parsing, rendering
   and comment handling live in `comment.py` with unit tests and an
   integration test that runs the real `action.yml` script against a fake
   GitHub API.
