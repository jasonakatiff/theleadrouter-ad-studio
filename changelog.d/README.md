# Changelog Fragments (`changelog.d/`)

`CHANGELOG.md` is a frozen archive so concurrent branches never conflict at the top of one file.

Every code change adds `changelog.d/<YYYY-MM-DD>-<plan-slug>.md` with:

```markdown
## [YYYY-MM-DD]

### Added
- Concise description of user or architectural outcome.

Plan: docs/plans/<plan-slug>.md
Tests: X passing, 0 failing
```

Validated automatically by `python3 scripts/gates/check_changelog.py`.
