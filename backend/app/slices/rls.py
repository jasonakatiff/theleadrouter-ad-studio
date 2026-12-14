"""PostgreSQL Row-Level Security (RLS) foundation, session scoping, and catalog audit."""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any

from sqlalchemy import event, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.slices.workspace_scope import require_workspace_id

RLS_ROLE = "adstudio_app"
RLS_SYSTEM_ROLE = "adstudio_system"
RLS_GUC = "app.current_workspace_id"
RLS_POLICY = "workspace_isolation"
RLS_SYSTEM_POLICY = "system_maintenance"
IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

# Canonical registry of all 50 workspace-scoped tables with active forced PostgreSQL RLS.
RLS_ENFORCED_TABLES: tuple[str, ...] = (
    "account_snapshots",
    "account_sync_jobs",
    "ad_insights",
    "ad_styles",
    "analytics_accounts",
    "analytics_ads",
    "analytics_audit",
    "analytics_insights",
    "analytics_sources",
    "analytics_staged_rows",
    "api_usage_logs",
    "brand_profiles",
    "brand_scraped_ads",
    "brand_scrapes",
    "brands",
    "campaign_presets",
    "creative_assets",
    "creative_events",
    "customer_profiles",
    "delivery_jobs",
    "delivery_mutations",
    "delivery_notifications",
    "delivery_post_attempts",
    "delivery_staged_insights",
    "delivery_syncs",
    "facebook_ads",
    "facebook_adsets",
    "facebook_campaigns",
    "facebook_pages",
    "generated_ads",
    "google_ads_connections",
    "keyword_blacklist",
    "leadrouter_connections",
    "leadrouter_defaults",
    "managed_ads",
    "meta_ads_connections",
    "page_blacklist",
    "plugin_installations",
    "plugin_runs",
    "products",
    "prompts",
    "saved_searches",
    "scraped_ads",
    "search_logs",
    "tiktok_ads_connections",
    "verticals",
    "winning_ads",
    "workspace_account_grants",
    "workspace_accounts",
    "workspace_audit_events",
)


def _valid_identifier(name: str) -> str:
    if not isinstance(name, str) or not IDENTIFIER_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def _current_schema(connection: Any) -> str:
    raw = connection.execute(text("SELECT current_schema()")).scalar() or "public"
    return _valid_identifier(str(raw))


def ensure_rls_role(connection: Any) -> None:
    """Create non-superuser NOBYPASSRLS roles for slice requests and system maintenance."""
    schema = _current_schema(connection)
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
        connection.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO {role}'))
        connection.execute(
            text(
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO {role}'
            )
        )
        connection.execute(
            text(
                f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO {role}'
            )
        )
        connection.execute(
            text(
                f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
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
    sys_expr = f"current_user = '{sys_role}'"
    return [
        f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY',
        f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY',
        f'DROP POLICY IF EXISTS {policy} ON "{tbl}"',
        f'CREATE POLICY {policy} ON "{tbl}" FOR ALL TO {app_role} USING ({expr}) WITH CHECK ({expr})',
        f'DROP POLICY IF EXISTS {sys_policy} ON "{tbl}"',
        f'CREATE POLICY {sys_policy} ON "{tbl}" FOR ALL TO {sys_role} USING ({sys_expr}) WITH CHECK ({sys_expr})',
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


def _apply_rls_on_target(target: Any, role_name: str, workspace_id: str) -> None:
    role = _valid_identifier(role_name)
    target.execute(text(f"SET LOCAL ROLE {role}"))
    target.execute(
        text("SELECT set_config(:guc, :ws_id, true)"),
        {"guc": RLS_GUC, "ws_id": workspace_id},
    )


def _reapply_session_rls(session: Session, _transaction: Any, connection: Any) -> None:
    if getattr(connection.dialect, "name", "") != "postgresql":
        return
    if session.info.get("_adstudio_rls_applying"):
        return
    mode = session.info.get("_adstudio_rls_mode")
    if mode == "workspace":
        ws_id = require_workspace_id(session.info.get("_adstudio_rls_workspace_id"))
        _apply_rls_on_target(connection, RLS_ROLE, ws_id)
    elif mode == "system":
        _apply_rls_on_target(connection, RLS_SYSTEM_ROLE, "")


if not getattr(Session, "_adstudio_rls_after_begin_attached", False):
    event.listen(Session, "after_begin", _reapply_session_rls)
    setattr(Session, "_adstudio_rls_after_begin_attached", True)


def activate_workspace_rls(session_or_conn: Any, workspace_id: str | None) -> str:
    """Drop transaction role to adstudio_app (NOBYPASSRLS) and persist across Session commits."""
    resolved = require_workspace_id(workspace_id)
    if isinstance(session_or_conn, Session):
        session_or_conn.info["_adstudio_rls_mode"] = "workspace"
        session_or_conn.info["_adstudio_rls_workspace_id"] = resolved
        if getattr(session_or_conn.get_bind().dialect, "name", "") != "postgresql":
            return resolved
        session_or_conn.info["_adstudio_rls_applying"] = True
        try:
            _apply_rls_on_target(session_or_conn, RLS_ROLE, resolved)
        finally:
            session_or_conn.info.pop("_adstudio_rls_applying", None)
        return resolved

    _apply_rls_on_target(session_or_conn, RLS_ROLE, resolved)
    return resolved


def activate_system_rls(session_or_conn: Any) -> None:
    """Switch transaction role to adstudio_system for cross-workspace maintenance/workers."""
    if isinstance(session_or_conn, Session):
        session_or_conn.info["_adstudio_rls_mode"] = "system"
        session_or_conn.info.pop("_adstudio_rls_workspace_id", None)
        if getattr(session_or_conn.get_bind().dialect, "name", "") != "postgresql":
            return
        session_or_conn.info["_adstudio_rls_applying"] = True
        try:
            _apply_rls_on_target(session_or_conn, RLS_SYSTEM_ROLE, "")
        finally:
            session_or_conn.info.pop("_adstudio_rls_applying", None)
        return

    _apply_rls_on_target(session_or_conn, RLS_SYSTEM_ROLE, "")


def clear_rls_context(session_or_conn: Any) -> None:
    """Clear Session-persisted RLS role/workspace metadata and reset active transaction role."""
    if isinstance(session_or_conn, Session):
        session_or_conn.info.pop("_adstudio_rls_mode", None)
        session_or_conn.info.pop("_adstudio_rls_workspace_id", None)
        session_or_conn.info.pop("_adstudio_rls_applying", None)
        if not session_or_conn.in_transaction():
            return
        if not session_or_conn.is_active:
            session_or_conn.rollback()
            return
        if getattr(session_or_conn.get_bind().dialect, "name", "") == "postgresql":
            try:
                session_or_conn.execute(text("RESET ROLE"))
                session_or_conn.execute(
                    text("SELECT set_config(:guc, '', true)"), {"guc": RLS_GUC}
                )
            except SQLAlchemyError:
                session_or_conn.rollback()


def audit_database_rls(
    connection: Any, expected_tables: Iterable[str] = RLS_ENFORCED_TABLES
) -> list[str]:
    """Verify pg_class forced RLS flags and pg_policies entries for expected workspace tables."""
    schema = _current_schema(connection)
    findings: list[str] = []
    for raw_name in expected_tables:
        tbl = _valid_identifier(raw_name)
        row = connection.execute(
            text(
                """
                SELECT c.relrowsecurity, c.relforcerowsecurity
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema AND c.relname = :tbl AND c.relkind = 'r'
                """
            ),
            {"schema": schema, "tbl": tbl},
        ).fetchone()
        if row is None:
            findings.append(f"{tbl}: table missing from {schema} schema")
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
                WHERE schemaname = :schema AND tablename = :tbl AND policyname = :policy
                """
            ),
            {"schema": schema, "tbl": tbl, "policy": RLS_POLICY},
        ).scalar()
        if not has_policy:
            findings.append(f"{tbl}: missing '{RLS_POLICY}' policy in pg_policies")
    return findings
