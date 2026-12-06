# Ad Studio Monorepo, Vertical Slices, Table Isolation & Test Harness — Phase 0

Status: complete (verified locally; ready for PR)
Started: 2026-12-06

## Outcome

Establish automated engineering gates, monorepo package workspaces, 69-table slice ownership boundaries, forced PostgreSQL Row-Level Security (RLS), conflict-free changelog fragments, and strict web/worker runtime separation in `jasonakatiff/theleadrouter-ad-studio` before moving domain slices, while keeping all Railway one-click template paths (`backend/`, `frontend/`, `railway.toml`, `.railway/`) backward-compatible.

## Decisions Recorded

1. **Runtime stack (confirmed 2026-12-06):** Keep Python (FastAPI + SQLAlchemy) and React (Vite, upgrading frontend to strict TypeScript on new and moved slices) inside the standalone public Ad Studio monorepo, enforcing LeadRouter-grade engineering gates across both Python and TypeScript.
2. **Physical PostgreSQL table isolation & Row-Level Security (confirmed 2026-12-06):** Keep a single PostgreSQL `public` schema for seamless self-hosted Railway v2 upgrades while enforcing slice-owned `models.py` modules, an AST gate banning cross-slice foreign keys and joins, mandatory `with_workspace` ORM scoping, and forced **PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`)** enforced through transaction-local `SET LOCAL ROLE adstudio_app` (`NOSUPERUSER NOBYPASSRLS`) and `set_config('app.current_workspace_id', workspace_id, true)` in `app.slices.rls`.

## Oversized Files

Measured on `main` (2026-12-06):

- `frontend/src/pages/ImageAds.jsx` (1,564 lines) — recorded in `scripts/gates/file-size-baseline.json` (reference only in Phase 0; split during `creative_studio` slice migration).
- `frontend/src/pages/Research.jsx` (1,071 lines) — recorded in `scripts/gates/file-size-baseline.json` (reference only in Phase 0; split during `research` slice migration).
- `backend/app/models.py` (958 lines) — under the 1,000-line ceiling; capped immediately so no new model lands in the global schema file.

## Acceptance Criteria

- [x] Root workspace manifests (`package.json`, `pyproject.toml`), DB-free package directories (`packages/py/`, `packages/ts/`), sealed slice roots (`backend/app/slices/`, `frontend/src/features/`), and team engineering rules (`.claude/rules/engineering-standards.md`) exist on disk and pass `scripts/check_public_hygiene.py`.
- [x] `scripts/gates/check_file_size.py` fails when any production `.py`, `.js`, `.jsx`, `.ts`, or `.tsx` file exceeds 1,000 lines outside `scripts/gates/file-size-baseline.json`, exceeds its baseline `max`, or shrinks without ratcheting `max` down.
- [x] `scripts/gates/check_boundaries.py` enforces package and slice boundaries across Python and JavaScript/TypeScript: packages never import `backend/app` or `frontend/src`; code outside a slice imports only `app.slices.<slice>` (`__init__.py`) or `features/<slice>` (`index` or browser-safe `client` entry); `client` slice entries never import server-only modules; domain/service modules never add new imports into UI/route shells.
- [x] `scripts/gates/check_table_isolation.py` maps all 69 tables in `scripts/gates/slice-table-ownership.json` across the 9 slices (`platform`, `telemetry`, `catalog`, `research`, `connections`, `creative_studio`, `delivery`, `analytics`, `plugins`), fails on any new cross-slice `ForeignKey` (beyond root `workspaces.id` and `users.id` and the shrink-only `scripts/gates/table-isolation-baseline.json`), fails when any slice workspace table omits forced PostgreSQL RLS registration in `RLS_ENFORCED_TABLES`, and fails when a slice queries a workspace-scoped model without `with_workspace`.
- [x] `backend/app/slices/rls.py` and `backend/startup.py` provision the `adstudio_app` (`NOSUPERUSER NOBYPASSRLS`) role, apply forced fail-closed `workspace_isolation` policies to registered workspace tables on both fresh and upgraded installs, scope transactions via `activate_workspace_rls(db, workspace_id)` without connection-pool leakage, and verify `pg_class`/`pg_policies` state via `audit_database_rls`.
- [x] `scripts/gates/check_test_integrity.py` and `scripts/gates/verify_pure_move.py` reject `.only`/`fit`/`fdescribe`, reject new test skips lacking `skip-reason: #<issue>`, verify test runner registration (rescuing `tests/unit/workflow-prototype.test.ts` into Vitest), and validate `.moves/*.json` forwarding shims on Strangler move PRs.
- [x] `scripts/gates/check_changelog.py` freezes `CHANGELOG.md` by SHA-256 digest and validates `changelog.d/<YYYY-MM-DD>-<slug>.md` fragments carrying a date heading, plan or issue link, and test counts.
- [x] `backend/app/main.py` no longer starts `DeliveryWorkers` (`posting`, `sync`, `analytics`) inside the FastAPI web process; `backend/app/sync_worker.py` owns background worker startup and graceful shutdown in daemon mode.
- [x] `.github/workflows/test.yml` runs `python3 scripts/gates/run_all.py` and `tests/test_engineering_gates.py` as a CI gate alongside existing `backend-tests`, `frontend-tests`, `deployment-images`, and `installation` workflows.

## Phase 0: Tests

- `tests/test_engineering_gates.py`: Verified initial RED failure (`ModuleNotFoundError: No module named 'scripts.gates'` and `workers.start` assertion failure on `backend/app/main.py`, followed by RED failure on the added RLS gate parameter), then verified all 9 root gate + public-hygiene tests GREEN.
- `backend/tests/security/test_postgres_rls.py`: Verified against a real disposable localhost PostgreSQL 15 instance that `activate_workspace_rls` drops superuser sessions to `adstudio_app` (`NOBYPASSRLS`), hides other workspaces from raw unscoped `SELECT`/`UPDATE`/`DELETE`, rejects cross-workspace `INSERT` via PostgreSQL RLS, resets cleanly on commit/rollback, and fails closed when `app.current_workspace_id` is unset.

## Verification

- Static & hygiene gates (`python3 scripts/gates/run_all.py`): 7/7 gates PASS, 0 violations.
- Root gate & public-hygiene unit tests: 9 passed, 0 failed.
- Frontend Vitest unit suite (`npm --prefix frontend run test:unit`): 21 test files, 120 tests passed (including 22 tests in rescued `tests/unit/workflow-prototype.test.ts`); `npm --prefix frontend run build` succeeded.
- Railway one-click template check (`npm --prefix .railway run check`): passed (`tsc --noEmit` + `verify.ts`).
- Live disposable PostgreSQL 15 backend pytest verification: 650 passed across the full suite plus `test_postgres_rls.py`, `test_installation_bootstrap.py`, `test_account_sync.py`, and `posting/test_api.py` (38/38 passed in 37.3s); disposable PostgreSQL clusters stopped, ports verified closed, and temporary data moved to Trash.

## Release and Documentation

Internal engineering architecture, PostgreSQL RLS foundation, and CI gate suite; customer runtime behavior and Railway installation UX remain unchanged, with background delivery/analytics loops consolidated onto the dedicated worker service.

## Unresolved Questions

None.
