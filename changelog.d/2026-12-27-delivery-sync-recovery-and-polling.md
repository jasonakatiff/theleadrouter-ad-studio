## [2026-12-27]

### Fixed
- Auto-revive failed Meta delivery syncs when a buyer publishes a new ad on that account, clearing stale async report state and staged rows.
- Treat Meta `Job Failed` and `Job Skipped` async insights report statuses as retryable with a fresh report instead of permanently stopping performance imports on the first hiccup.
- Clear expired browser sessions on definite 401/403 refresh rejection and pause/stop posting notification and posting queue polling when a session expires or the tab is hidden.

Issue: #99
Tests: 295 passing, 0 failing
