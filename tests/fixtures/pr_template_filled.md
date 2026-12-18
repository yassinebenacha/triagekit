## What this changes

`triagekit issues` no longer counts the headings of an empty issue form as
reproduction steps, so blank forms stop scoring as actionable.

## Why

Fixes #41. Maintainers using issue forms saw every new issue marked actionable.

## Checklist

- [x] Tests added or updated, and `PYTHONPATH=src python -m pytest` passes
- [x] No new runtime dependency (the package is standard library only), or the reason is given above
- [x] New flags or behaviour are documented in `--help` and `docs/USAGE.md`
- [x] `CHANGELOG.md` has an entry under Unreleased
- [x] triagekit still only reports: nothing closes, labels or edits issues or PRs
