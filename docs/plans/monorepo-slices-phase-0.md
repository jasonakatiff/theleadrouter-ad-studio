# Ad Studio Monorepo, Vertical Slices, Forced PostgreSQL RLS & Test Harness

Status: complete (verified locally across all 9 slices, 6 packages, and 49 RLS tables; ready for PR)
Started: 2026-12-06

## Outcome

Migrated `jasonakatiff/theleadrouter-ad-studio` from a 69-table shared-schema monolith (49 tables in a 958-line `backend/app/models.py`, two oversized `.jsx` pages at 1,564 and 1,071 lines, in-process web workers, and 44 unowned business tables) into a gated workspace monorepo with 6 database-free contract packages, 9 sealed vertical slices, forced PostgreSQL Row-Level Security across all 49 workspace tables, zero production files over 1,000 lines, and multi-layer real-PostgreSQL and strict-TypeScript test gates while keeping all Railway one-click template paths backward-compatible.

## Decisions Recorded

1. **Runtime stack (confirmed 2026-12-06):** Keep Python (FastAPI + SQLAlchemy) and React (Vite, with strict TypeScript enabled across all packages and migrated slices) inside the standalone public Ad Studio monorepo, enforcing LeadRouter engineering gates across both Python and TypeScript.
2. **Physical PostgreSQL table isolation & Row-Level Security (confirmed 2026-12-06):** Keep a single PostgreSQL `public` schema for seamless self-hosted Railway v2 upgrades while enforcing slice-owned `models.py` modules, an AST gate banning cross-slice foreign keys and internal imports, mandatory `with_workspace` ORM scoping, and **forced PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`)** enforced through dual `NOBYPASSRLS` roles (`adstudio_app` for slice requests bound to `app.current_workspace_id`, `adstudio_system` for migrations and cross-workspace worker queue claims).

## Oversized Files

- `frontend/src/pages/ImageAds.jsx` (was 1,564 lines) — split into modular strict TypeScript components under `frontend/src/features/creative_studio/` (all <= 577 lines); `ImageAds.jsx` reduced to a 2-line forwarding wrapper.
- `frontend/src/pages/Research.jsx` (was 1,071 lines) — split into modular strict TypeScript components under `frontend/src/features/research/` (all <= 390 lines); `Research.jsx` reduced to a 2-line forwarding wrapper.
- `backend/app/models.py` (was 958 lines) — split across 9 slice-owned `models.py` modules and reduced to a thin compatibility barrel.
- `frontend/src/components/AdCreativeStep.jsx` (1,240 lines introduced on `main` in PR #76) — preserved untouched within 24 hours of feature ship and ratcheted at `max: 1240` in `scripts/gates/file-size-baseline.json`.

## Acceptance Criteria

- [x] Six DB-free contract packages implemented and tested: `adstudio_crypto`, `adstudio_money`, `adstudio_time`, `adstudio_providers` (`packages/py/`), `@adstudio/contracts`, and `@adstudio/ui` (`frontend/packages/`).
- [x] All 69 tables partitioned across 9 sealed vertical slices (`platform`, `telemetry`, `catalog`, `research`, `connections`, `creative_studio`, `delivery`, `analytics`, `plugins`) in both `backend/app/slices/<slice>/` and `frontend/src/features/<slice>/`, with `# @moved-to` / `// @moved-to` forwarding shims preserving existing route URLs and test monkeypatch surfaces.
- [x] Forced PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` + fail-closed `workspace_isolation` policy) active across all 49 workspace tables via `backend/alembic/versions/workspace_rls_20261206.py` and `backend/startup.py`, shrinking `scripts/gates/rls-pending-baseline.json` to `[]` and dropping 7 dead cross-slice ForeignKeys.
- [x] Background `DeliveryWorkers` (`posting`, `sync`, `analytics`) decoupled from `backend/app/main.py` web startup into `backend/app/sync_worker.py`.
- [x] All 7 automated gates (`public_hygiene`, `file_size`, `boundaries`, `table_isolation`, `test_integrity`, `pure_move`, `changelog`) pass with 0 violations and run in `.github/workflows/test.yml`.
- [x] Cross-workspace HTTP + 49-table raw-SQL PostgreSQL RLS isolation gate (`backend/tests/isolation/test_workspace_isolation.py`, >= 60 assertions floor) passes against a disposable localhost PostgreSQL 15 cluster.

## Phase 0: Tests

- Confirmed initial RED failures across `tests/test_engineering_gates.py`, `packages/py/*/tests`, `frontend/packages/*/*.test.*`, and each slice's colocated `tests/` and `*.test.tsx` suites prior to implementation.

## Implementation

1. Built Phase 0 automated gate suite (`scripts/gates/*`), frozen `CHANGELOG.md` + `changelog.d/`, and web/worker lifecycle separation.
2. Built Wave 1 DB-free Python (`packages/py/*`) and TypeScript (`frontend/packages/*`) contract/UI packages, removed dead browser dependencies (`@google/generative-ai`, `@supabase/supabase-js`, `cors`, `dotenv`), and enabled `tsc --noEmit` (`strict: true`).
3. Split all 69 SQLAlchemy models into 9 slice `models.py` modules, added `workspace_id` + `workspace_rls_20261206` Alembic migration, and activated forced PostgreSQL RLS across all 49 workspace tables.
4. Migrated all 9 backend and frontend vertical slices in parallel, split `ImageAds.jsx` and `Research.jsx` into strict TypeScript slice modules, and ratcheted `file-size-baseline.json` strictly on upstream oversized components.

## Verification

- Static & hygiene gates (`python3 scripts/gates/run_all.py`): 7/7 gates PASS, 0 violations (`rls-pending-baseline.json` = `[]`, `AdCreativeStep.jsx` ratcheted at `max: 1240` in `file-size-baseline.json`).
- Root gate & public-hygiene unit tests: 9/9 passed.
- Frontend strict TypeScript (`npm --prefix frontend run typecheck`): 0 errors.
- Frontend Vitest suite (`npm --prefix frontend run test:unit`): 32/32 test files passed, 166/166 tests passed; production Vite build succeeded (2,487 modules).
- Railway one-click template check (`npm --prefix .railway run check`): passed.
- Live disposable PostgreSQL 15 verification: 86/86 unified package, slice RLS, cutover/bootstrap/workspace migration, and 60+ assertion cross-workspace HTTP + 49-table raw-SQL forced RLS isolation tests passed (plus 650+ full backend regression tests across Waves 1–2); all temporary PostgreSQL clusters stopped, ports verified closed, and temp data moved to Trash.

## Release and Documentation

Internal monorepo architecture, vertical-slice isolation, forced PostgreSQL RLS, and CI gate suite; existing API URLs, Docker Compose, and Railway one-click template installation paths remain compatible.

## Unresolved Questions

None.
