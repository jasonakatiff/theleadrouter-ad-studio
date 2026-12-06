"""Platform slice front-door contract and live PostgreSQL RLS isolation tests."""

from __future__ import annotations

import os
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter
import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.security import get_password_hash
from app.database import Base
from app.slices.platform import (
    DOCS,
    SettingsRoute,
    User,
    Workspace,
    WorkspaceAccount,
    WorkspaceAccountGrant,
    WorkspaceAuditEvent,
    WorkspaceMembership,
    api_keys_router,
    auth_router,
    help_router,
    installation_router,
    query_workspace_accounts_rls,
    query_workspace_audit_events_rls,
    themes_router,
    users_router,
    workspaces_router,
)
from app.slices.rls import (
    RLS_ROLE,
    activate_workspace_rls,
    audit_database_rls,
    ensure_rls_foundation,
)


def _isolated_engine():
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        raise RuntimeError("Platform RLS tests require an isolated localhost test_* PostgreSQL database")
    return create_engine(url, pool_size=1, max_overflow=0)


def test_platform_front_door_exports_routers_and_forwarding_shims():
    from app.api.v1 import api_keys, auth, help as help_shim, installation, themes, users
    from app.api.v2 import workspaces

    routers = (
        auth_router,
        users_router,
        api_keys_router,
        themes_router,
        help_router,
        installation_router,
        workspaces_router,
    )
    for item in routers:
        assert isinstance(item, APIRouter)

    assert auth.router is auth_router
    assert users.router is users_router
    assert api_keys.router is api_keys_router
    assert themes.router is themes_router
    assert help_shim.router is help_router
    assert installation.router is installation_router
    assert workspaces.router is workspaces_router

    assert help_shim.DOCS == DOCS
    assert DOCS.is_dir()
    assert themes.httpx is httpx
    assert api_keys.SettingsRoute is SettingsRoute
    assert themes.SettingsRoute is SettingsRoute
    assert workspaces.SettingsRoute is SettingsRoute

    auth_paths = {route.path for route in auth_router.routes}
    assert {"/register", "/login", "/login/json", "/refresh", "/logout", "/me"} <= auth_paths

    workspace_paths = {route.path for route in workspaces_router.routes}
    assert {
        "/workspaces",
        "/workspaces/{workspace_id}/connections",
        "/workspaces/{workspace_id}/audit",
    } <= workspace_paths


def test_platform_workspace_rls_hides_foreign_rows_even_from_raw_sql():
    engine = _isolated_engine()
    session_factory = sessionmaker(bind=engine)

    ws_a_id = f"test-ws-alpha-{uuid4()}"
    ws_b_id = f"test-ws-beta-{uuid4()}"
    user_a_id = str(uuid4())
    user_b_id = str(uuid4())
    acct_a_id = str(uuid4())
    acct_b_id = str(uuid4())
    audit_a_id = str(uuid4())
    audit_b_id = str(uuid4())

    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        ensure_rls_foundation(conn)
        findings = audit_database_rls(
            conn,
            ("workspace_accounts", "workspace_account_grants", "workspace_audit_events"),
        )
        assert findings == [], findings

    try:
        with session_factory() as seed_db:
            seed_db.add_all(
                [
                    User(
                        id=user_a_id,
                        email=f"test-platform-rls-a-{uuid4()}@example.com",
                        hashed_password=get_password_hash("test-password-a"),
                        name="test-rls-admin-a",
                        is_active=True,
                    ),
                    User(
                        id=user_b_id,
                        email=f"test-platform-rls-b-{uuid4()}@example.com",
                        hashed_password=get_password_hash("test-password-b"),
                        name="test-rls-admin-b",
                        is_active=True,
                    ),
                    Workspace(id=ws_a_id, name="test-rls-workspace-alpha"),
                    Workspace(id=ws_b_id, name="test-rls-workspace-beta"),
                ]
            )
            seed_db.flush()
            seed_db.add_all(
                [
                    WorkspaceMembership(
                        workspace_id=ws_a_id,
                        user_id=user_a_id,
                        role="admin",
                        is_active=True,
                    ),
                    WorkspaceMembership(
                        workspace_id=ws_b_id,
                        user_id=user_b_id,
                        role="admin",
                        is_active=True,
                    ),
                    WorkspaceAccount(
                        id=acct_a_id,
                        workspace_id=ws_a_id,
                        provider="meta",
                        external_account_id="act_test_alpha",
                    ),
                    WorkspaceAccount(
                        id=acct_b_id,
                        workspace_id=ws_b_id,
                        provider="meta",
                        external_account_id="act_test_beta",
                    ),
                ]
            )
            seed_db.flush()
            seed_db.add_all(
                [
                    WorkspaceAccountGrant(
                        workspace_id=ws_a_id,
                        account_id=acct_a_id,
                        user_id=user_a_id,
                        can_sync=True,
                        is_active=True,
                    ),
                    WorkspaceAccountGrant(
                        workspace_id=ws_b_id,
                        account_id=acct_b_id,
                        user_id=user_b_id,
                        can_sync=True,
                        is_active=True,
                    ),
                    WorkspaceAuditEvent(
                        id=audit_a_id,
                        workspace_id=ws_a_id,
                        actor_user_id=user_a_id,
                        action="workspace.created",
                        resource_id=ws_a_id,
                        details={"scope": "alpha"},
                    ),
                    WorkspaceAuditEvent(
                        id=audit_b_id,
                        workspace_id=ws_b_id,
                        actor_user_id=user_b_id,
                        action="workspace.created",
                        resource_id=ws_b_id,
                        details={"scope": "beta"},
                    ),
                ]
            )
            seed_db.commit()

        with session_factory() as db_a:
            activate_workspace_rls(db_a, ws_a_id)

            raw_audits = db_a.execute(
                text(
                    "SELECT id, workspace_id FROM workspace_audit_events "
                    "WHERE id IN (:a_id, :b_id)"
                ),
                {"a_id": audit_a_id, "b_id": audit_b_id},
            ).fetchall()
            assert raw_audits == [(audit_a_id, ws_a_id)]

            raw_accounts = db_a.execute(
                text(
                    "SELECT id, workspace_id FROM workspace_accounts "
                    "WHERE id IN (:a_id, :b_id)"
                ),
                {"a_id": acct_a_id, "b_id": acct_b_id},
            ).fetchall()
            assert raw_accounts == [(acct_a_id, ws_a_id)]

            raw_grants = db_a.execute(
                text(
                    "SELECT account_id, workspace_id FROM workspace_account_grants "
                    "WHERE account_id IN (:a_id, :b_id)"
                ),
                {"a_id": acct_a_id, "b_id": acct_b_id},
            ).fetchall()
            assert raw_grants == [(acct_a_id, ws_a_id)]

            orm_accounts = query_workspace_accounts_rls(db_a, ws_a_id)
            assert [row.id for row in orm_accounts] == [acct_a_id]

            orm_audits = query_workspace_audit_events_rls(db_a, ws_a_id)
            assert [row.id for row in orm_audits] == [audit_a_id]

            blocked_update = db_a.execute(
                text(
                    "UPDATE workspace_accounts SET external_account_id = 'act_hijack' "
                    "WHERE id = :b_id"
                ),
                {"b_id": acct_b_id},
            )
            assert blocked_update.rowcount == 0

            blocked_delete = db_a.execute(
                text("DELETE FROM workspace_audit_events WHERE id = :b_id"),
                {"b_id": audit_b_id},
            )
            assert blocked_delete.rowcount == 0

            with pytest.raises(DBAPIError):
                db_a.execute(
                    text(
                        "INSERT INTO workspace_audit_events "
                        "(id, workspace_id, actor_user_id, action, resource_id, details) "
                        "VALUES (:id, :ws_id, :actor, 'spoof.write', :ws_id, '{}'::json)"
                    ),
                    {"id": str(uuid4()), "ws_id": ws_b_id, "actor": user_a_id},
                )
            db_a.rollback()

        with session_factory() as db_unscoped:
            db_unscoped.execute(text(f"SET LOCAL ROLE {RLS_ROLE}"))
            assert (
                db_unscoped.execute(
                    text(
                        "SELECT id FROM workspace_audit_events WHERE id IN (:a_id, :b_id)"
                    ),
                    {"a_id": audit_a_id, "b_id": audit_b_id},
                ).fetchall()
                == []
            )
            db_unscoped.rollback()
    finally:
        with session_factory() as cleanup_db:
            for ws_id in (ws_a_id, ws_b_id):
                ws_row = cleanup_db.get(Workspace, ws_id)
                if ws_row is not None:
                    cleanup_db.delete(ws_row)
            for uid in (user_a_id, user_b_id):
                u_row = cleanup_db.get(User, uid)
                if u_row is not None:
                    cleanup_db.delete(u_row)
            cleanup_db.commit()
        engine.dispose()
