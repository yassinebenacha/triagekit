# triagekit design principles

1. **Transparent heuristics.** Every score and classification lists its
   reasons. A maintainer should always see *why* something was flagged.
2. **Reputation, not detection.** AI-generated-code detection is unreliable
   and adversarial. Outcomes are not: merge rate, review engagement, volume
   across repos. triagekit measures outcomes from public GitHub data.
3. **Advise, never act.** triagekit reports and comments. It never closes,
   labels, edits or blocks anything. Maintainers decide.
4. **New contributors are neutral.** "no PR history" is a fact, not a strike.
5. **Deterministic core, optional LLM.** Everything works offline of any AI
   provider; the LLM review is opt-in, provider-agnostic, JSON-validated, and
   its failure degrades gracefully to the deterministic report.
6. **No secrets anywhere but the environment.** `GITHUB_TOKEN`,
   `TRIAGEKIT_LLM_API_KEY` come from env vars. Config files never carry keys.
7. **stdlib only.** The package has zero dependencies; the Action needs only
   bash, jq and curl, all present on GitHub runners.
