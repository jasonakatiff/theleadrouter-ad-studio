## [2026-12-06]

### Added
- Monorepo DB-free contract packages: Python `adstudio_crypto`, `adstudio_money`, `adstudio_time`, `adstudio_providers` (`packages/py/`) and strict TypeScript `@adstudio/contracts`, `@adstudio/ui` (`frontend/packages/`).
- Nine sealed vertical slices (`platform`, `telemetry`, `catalog`, `research`, `connections`, `creative_studio`, `delivery`, `analytics`, `plugins`) across `backend/app/slices/` and `frontend/src/features/`.
- Forced PostgreSQL Row-Level Security (`ENABLE/FORCE ROW LEVEL SECURITY` via `adstudio_app` and `adstudio_system` `NOBYPASSRLS` roles + transaction-local `app.current_workspace_id`) across all 49 workspace tables (`workspace_rls_20261206`), verified by live `pg_class`/`pg_policies` audits and a 60+ assertion cross-workspace isolation gate.
- Seven CI engineering gates (`scripts/gates/run_all.py`): 1,000-line file-size ratchet (ratcheted to 0 oversized files), import boundaries, table/RLS isolation, test integrity, pure-move shim verification, changelog fragments, and public hygiene.

### Changed
- Split `ImageAds.jsx` (1,564 lines), `Research.jsx` (1,071 lines), and `backend/app/models.py` (958 lines) into typed slice modules under the 1,000-line ceiling, leaving thin forwarding shims.
- Decoupled background `DeliveryWorkers` from `backend/app/main.py` web startup into `backend/app/sync_worker.py` and removed unused browser dependencies (`@google/generative-ai`, `@supabase/supabase-js`, `cors`, `dotenv`).

Plan: docs/plans/monorepo-slices-phase-0.md
Tests: 908 passing, 0 failing
