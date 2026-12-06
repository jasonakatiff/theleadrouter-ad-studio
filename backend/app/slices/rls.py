"""PostgreSQL Row-Level Security (RLS) foundation, session scoping, and catalog audit."""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any

from sqlalchemy import inspect, text

from app.slices.workspace_scope import require_workspace_id

RLS_ROLE = "adstudio_app"
RLS_SYSTEM_ROLE = "adstudio_system"
RLS_GUC = "app.current_workspace_id"
RLS_POLICY = "workspace_isolation"
RLS_SYSTEM_POLICY = "system_maintenance"
IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

# Canonical registry of workspace-scoped tables with active forced PostgreSQL RLS.
# Every non-global table moved into backend/app/slices/<slice>/models.py must register here.
RLS_ENFORCED_TABLES: tuple[str, ...] = ()


def _valid_identifier(name: str) -> str:
    if not isinstance(name, str) or not IDENTIFIER_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def ensure_rls_role(connection: Any) -> None:
    """Create non-superuser NOBYPASSRLS roles for slice requests and system maintenance.

    - adstudio_app: assumed via SET LOCAL ROLE on workspace-scoped slice transactions;
      strictly subject to workspace_isolation policy (NOT a member of adstudio_system).
    - adstudio_system: granted to the migration/worker connection role (never to adstudio_app)
      so Alembic migrations and cross-workspace worker queue claims work even on non-superuser
      managed PostgreSQL services (Neon, RDS).
    """
    for role_name in (RLS_ROLE, RLS_SYSTEM_ROLE):
        role = _valid_identifier(role_name)
        exists = connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
        ).scalar()
        if not exists:
            connection.execute(
                text(
                    f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT"
                )
            )
        connection.execute(text(f"GRANT {role} TO CURRENT_USER"))
        connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        connection.execute(
            text(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"
            )
        )
        connection.execute(
            text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}")
        )
        connection.execute(
            text(
                f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
            )
        )


def enable_workspace_rls_sql(table_name: str) -> list[str]:
    """Return idempotent PostgreSQL DDL enabling forced fail-closed workspace RLS on a table."""
    tbl = _valid_identifier(table_name)
    app_role = _valid_identifier(RLS_ROLE)
    sys_role = _valid_identifier(RLS_SYSTEM_ROLE)
    policy = _valid_identifier(RLS_POLICY)
    sys_policy = _valid_identifier(RLS_SYSTEM_POLICY)
    expr = f"workspace_id = NULLIF(current_setting('{RLS_GUC}', true), '')"
    return [
        f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY',
        f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY',
        f'DROP POLICY IF EXISTS {policy} ON "{tbl}"',
        f'CREATE POLICY {policy} ON "{tbl}" FOR ALL TO {app_role} USING ({expr}) WITH CHECK ({expr})',
        f'DROP POLICY IF EXISTS {sys_policy} ON "{tbl}"',
        f'CREATE POLICY {sys_policy} ON "{tbl}" FOR ALL TO {sys_role} USING (true) WITH CHECK (true)',
    ]


def apply_workspace_rls(connection: Any, table_name: str) -> None:
    """Enable and force fail-closed workspace RLS on a single PostgreSQL table."""
    for ddl in enable_workspace_rls_sql(table_name):
        connection.execute(text(ddl))


def ensure_rls_foundation(
    connection: Any, extra_tables: Iterable[str] = ()
) -> None:
    """Ensure RLS roles/privileges and apply forced RLS to all existing registered tables."""
    ensure_rls_role(connection)
    existing = set(inspect(connection).get_table_names())
    for tbl in (*RLS_ENFORCED_TABLES, *extra_tables):
        if tbl in existing or tbl in extra_tables:
            apply_workspace_rls(connection, tbl)


def activate_workspace_rls(session_or_conn: Any, workspace_id: str | None) -> str:
    """Drop transaction role to adstudio_app (NOBYPASSRLS) and bind app.current_workspace_id."""
    resolved = require_workspace_id(workspace_id)
    role = _valid_identifier(RLS_ROLE)
    session_or_conn.execute(text(f"SET LOCAL ROLE {role}"))
    session_or_conn.execute(
        text("SELECT set_config(:guc, :ws_id, true)"),
        {"guc": RLS_GUC, "ws_id": resolved},
    )
    return resolved


def audit_database_rls(
    connection: Any, expected_tables: Iterable[str] = RLS_ENFORCED_TABLES
) -> list[str]:
    """Verify pg_class forced RLS flags and pg_policies entries for expected workspace tables."""
    findings: list[str] = []
    for raw_name in expected_tables:
        tbl = _valid_identifier(raw_name)
        row = connection.execute(
            text(
                """
                SELECT c.relrowsecurity, c.relforcerowsecurity
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = :tbl AND c.relkind = 'r'
                """
            ),
            {"tbl": tbl},
        ).fetchone()
        if row is None:
            findings.append(f"{tbl}: table missing from public schema")
            continue
        relrowsecurity, relforcerowsecurity = bool(row[0]), bool(row[1])
        if not relrowsecurity or not relforcerowsecurity:
            findings.append(
                f"{tbl}: RLS not forced (relrowsecurity={relrowsecurity}, relforcerowsecurity={relforcerowsecurity})"
            )
        has_policy = connection.execute(
            text(
                """
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public' AND tablename = :tbl AND policyname = :policy
                """
            ),
            {"tbl": tbl, "policy": RLS_POLICY},
        ).scalar()
        if not has_policy:
            findings.append(f"{tbl}: missing '{RLS_POLICY}' policy in pg_policies")
    return findings
