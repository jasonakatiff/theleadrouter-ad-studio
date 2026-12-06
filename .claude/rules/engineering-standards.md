# Packages & Vertical Slices — Engineering Rules

These rules adapt the LeadRouter monorepo standards to **theLeadRouter — Ad Studio** (`jasonakatiff/theleadrouter-ad-studio`) and are enforced by `python3 scripts/gates/run_all.py` in CI.

## 1. File Size Ratchet (Gated)

- No production source file (`.py`, `.js`, `.jsx`, `.ts`, `.tsx` under `backend/app`, `frontend/src`, `packages/py`, `packages/ts`, excluding tests and Alembic migrations) may exceed **1,000 lines**.
- Existing oversized files live in `scripts/gates/file-size-baseline.json` and only ratchet **down** (`python3 scripts/gates/check_file_size.py --write`).
- Every plan touching a baseline file must include an `## Oversized Files` section that splits the file below 1,000 lines or records an explicit issue reference.

## 2. Packages vs. Vertical Slices (Gated)

- **Packages (`packages/py/*`, `packages/ts/*`)** are strictly for stable-contract, database-free code: encryption (`adstudio-crypto`), minor-unit money math (`adstudio-money`), workspace-timezone utilities (`adstudio-time`), external provider SDK adapters (`adstudio-providers`), shared contracts (`@adstudio/contracts`), and design-system primitives (`@adstudio/ui`). Packages never import `backend/app` or `frontend/src` and never accept ORM models or database sessions.
- **Vertical slices (`backend/app/slices/<slice>/`, `frontend/src/features/<slice>/`)** own a product capability end-to-end: routes, domain logic, slice-owned `models.py`, slice-local `config.py`, state machines, UI, and colocated tests.
- Outside a slice, callers import **only** its declared front door:
  - Backend: `app.slices.<slice>` (`__init__.py`), never submodules (`models`, `service`, `router`).
  - Frontend: `features/<slice>` (`index.ts`) or `features/<slice>/client` (`client.ts` — verified free of Node/server-only imports).
- Domain/service layers (`backend/app/services`, `frontend/src/lib`, `frontend/src/utils`) never import UI or HTTP route layers (`backend/app/api`, `frontend/src/pages`, `frontend/src/components`).

## 3. Table, Workspace & PostgreSQL Row-Level Security Isolation (Gated)

- Every database table in the repository has exactly one slice owner in `scripts/gates/slice-table-ownership.json`.
- Cross-slice database `ForeignKey` constraints are banned (except references to root `workspaces.id` and `users.id`); legacy edges in `scripts/gates/table-isolation-baseline.json` only shrink. Cross-slice references pass plain UUID strings plus immutable JSON snapshots validated via the owning slice's service contract.
- **PostgreSQL Row-Level Security (RLS) is mandatory on all workspace-scoped tables:**
  - Every workspace table enables `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with a fail-closed `workspace_isolation` policy (`workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')` on both `USING` and `WITH CHECK`).
  - Slice transactions call `activate_workspace_rls(db, workspace_id)` (`app.slices.rls`), which executes `SET LOCAL ROLE adstudio_app` (`NOSUPERUSER NOBYPASSRLS`) and transaction-local `set_config('app.current_workspace_id', workspace_id, true)` so superuser/owner connections never bypass RLS and pooled connections never leak workspace state.
  - No workspace table inside `backend/app/slices/` may appear in `scripts/gates/rls-pending-baseline.json`; `check_table_isolation.py` and `audit_database_rls(conn)` enforce both static and live `pg_class`/`pg_policies` compliance.
- **Defense-in-depth:** Every workspace-owned slice query also filters through `with_workspace(stmt, workspace_id)` and every insert validates via `require_workspace_id(workspace_id)`.
- Scripts, workers, and routes target entities strictly by UUID `id`, never by mutable `name`, and abort when a required ID is missing.
- FastAPI web startup (`backend/app/main.py`) never starts background worker threads; daemon loops run exclusively in `backend/app/sync_worker.py`.

## 4. Data, Money, Timezone & State Invariants

- **Money safety:** Store and compute budgets, bids, and spend in integer minor units (`_minor`); never use floating-point arithmetic on money.
- **State machines:** Validate every job, sync, campaign, and plugin status transition before writing to the database.
- **Timezones:** Store timestamps as UTC `timestamptz`; compute reporting date boundaries in the workspace timezone (`::date::timestamp AT TIME ZONE tz`).
- **One contract shape:** Errors return `{ error: { code, message, details } }`; paginated lists return `{ data, pagination: { total, limit, offset, hasMore } }`; every client `fetch` checks `response.ok` before `.json()`.

## 5. Real-DB TDD, Test Integrity & Conflict-Free Changelogs (Gated)

- **Phase 0 RED first:** Write failing tests before implementation. Real-DB suites run against isolated localhost `test_*` PostgreSQL databases, never shared or live environments, using `test-` record prefixes.
- **No silent test weakening:** `.only` / `fit` / `fdescribe` are blocked; new skips require `skip-reason: #<issue>`; every test file must match a registered pytest or Vitest runner glob.
- **Pure-move Strangler PRs:** Declared in `.moves/<date>-<slug>.json`, keeping `# @moved-to` / `// @moved-to` forwarding shims at old paths until callers migrate.
- **Changelog fragments:** `CHANGELOG.md` is frozen; record every code change in `changelog.d/<YYYY-MM-DD>-<slug>.md` with `Plan:` (or `Issue:`) and `Tests:` lines.
