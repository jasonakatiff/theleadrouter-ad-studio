## [2026-12-06]

### Added
- Phase 0 monorepo engineering fence: 1,000-line file-size ratchet, Python and frontend package/slice import-boundary gate, 69-table slice ownership and cross-slice ForeignKey isolation gate, PostgreSQL Row-Level Security (`ENABLE/FORCE ROW LEVEL SECURITY` via `adstudio_app` `NOBYPASSRLS` role + transaction-local `app.current_workspace_id` GUC in `app.slices.rls`), `with_workspace` / `require_workspace_id` SQLAlchemy scoping helpers, test-integrity and pure-move Strangler verifiers, and `changelog.d/` fragment validation.
- Registered previously orphaned `tests/unit/workflow-prototype.test.ts` and future `packages/ts/*` + `backend/app/slices/*` test roots in Vitest and pytest.

### Changed
- Decoupled background `DeliveryWorkers` (`posting`, `sync`, `analytics`) from FastAPI web startup (`backend/app/main.py`) into the dedicated worker process (`backend/app/sync_worker.py`).

Plan: docs/plans/monorepo-slices-phase-0.md
Tests: 781 passing, 0 failing
