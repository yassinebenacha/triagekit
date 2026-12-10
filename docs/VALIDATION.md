# Research note: maintainer triage tools (project #2)

Written 2026-12-06, before any code, and kept as the evidence base for what
became triagekit. It is a research note, not a design document: some of the
planning language below ("our angle", "build order") describes the decisions
as they were made at the time.

## Problem evidence (strong, current, high-engagement)

- r/opensource, Jan 2026, 727 points / 109 comments: "Open source is being DDoSed by AI slop and GitHub is making it worse"
  - curl: "effectively being DDoSed" by AI-generated bug reports; ~20% of 2025 submissions were AI slop; volume spiked to 8x.
    Primary source, Daniel Stenberg, 2025-07-14: "about 20% of all submissions" were AI slop, ~5% genuine vulnerabilities
    https://daniel.haxx.se/blog/2025/07/14/death-by-a-thousand-slops/
  - OCaml rejected a 13,000-line AI PR: reviewing AI code is MORE taxing than human code.
  - Vue ecosystem (Anthony Fu): flooded with agent-generated PRs.
  - The thread itself asks for exactly three tools (below). Top comment (174 pts): cross-project reputation / web of trust.
  https://www.reddit.com/r/opensource/comments/1q3f89b/
- r/programming: "Godot is drowning in 'AI slop' code contributions" (1r7moxx)
- r/rust: "AI slop PRs are becoming a real pain to deal with" (1uedu67)
- r/opensource: "the maintainer burnout is real and it is getting worse" (1q76f90)
- r/opensource: "solo maintainer suddenly drowning in PRs/issues" (1pn9qpl)
- HN: "Please stop flooding our projects with AI slop to furnish your CV" (id 49474143)

## The three asks from the 727-point thread

1. Automated triage that checks whether a PR actually runs, addresses the issue, or references nonexistent functions (semantic, beyond rules).
2. Cross-project contributor reputation: "47 PRs across 30 repos, 3% merge rate" vs "12 merged PRs, 1.5 review cycles" — data is all in the GitHub API.
3. Better signals than contribution counts.

## Competition

- peakoss/anti-slop (859 stars, AGPL): 34 RULE-BASED PR checks, <15s, auto-close. Strong on PR gating, language-agnostic, from Coolify maintainers. Does NOT do issues, does NOT do semantic LLM checks, reputation only shallow ("user signals / contributor history" rules).
- Several tiny issue-triage actions (guillermoscript/repo-assistant, MrcDprm/issue-triage-action, etc.): low adoption, mostly auto-labeling only.

## Gap -> our angle

- ISSUE side is underserved (curl's pain is bug reports, not just PRs): label + dedupe + "does this report contain repro steps / real version numbers / plausible stack trace".
- SEMANTIC PR check (LLM): does the diff reference functions that exist, does it plausibly address the linked issue, size-vs-claim mismatch. Rules can't do this; anti-slop doesn't.
- CROSS-PROJECT REPUTATION: top-requested feature (174-pt comment), no product ships it. Computable from public GitHub API: merged/closed ratio, review cycles, spread across repos, account age.
- Provider-agnostic (any OpenAI-compatible endpoint, local models ok) + maintainer policy file. AGPL competition means MIT is a differentiator for adoption.

## Shape (as planned, 2026-12-06)

What shipped kept this shape but was renamed: the tool is `triagekit`, the commands are
`rep` / `issues` / `pr` / `digest`, and policy lives in `triagekit.json`. The
`copilot ...` names and `.github/copilot.yml` below are the original plan.

`maintainer-copilot` CLI + GitHub Action:
- `copilot issues`: label, dedupe (embedding-free: token overlap + LLM confirm), quality-score bug reports.
- `copilot pr`: semantic check of diff vs linked issue; reports findings as a review comment, never auto-closes (trust).
- `copilot rep <user>`: cross-project reputation summary from public API.
- Policy in `.github/copilot.yml`; LLM optional per-check; keys via env only.

## Risks

- GitHub could ship native triage (they added Copilot to issue creation). Mitigation: provider-agnostic, self-hostable, reputation is cross-project data they don't surface.
- LLM cost per PR: keep LLM off by default for rule-coverable checks; cache by diff hash.
- False positives on newcomers: report-as-comment, never auto-close; maintainers decide.

## Decision

VALIDATED. Build MVP next cycle (after impactest public yes/no lands), starting with `issues` + `rep` (no LLM needed for v0 of rep).
