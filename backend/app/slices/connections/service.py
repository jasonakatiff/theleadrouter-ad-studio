"""Domain service contracts and PostgreSQL RLS helpers for the connections slice."""

from __future__ import annotations

from collections.abc import Iterator
import threading
from typing import Optional

from fastapi import Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import get_db
from app.slices.platform import User
from app.slices.rls import activate_workspace_rls, ensure_rls_foundation
from app.slices.workspace_deps import DEFAULT_WORKSPACE_ID, resolve_and_activate_workspace
from app.slices.workspace_scope import require_workspace_id, with_workspace

from .models import (
    GoogleAdsConnection,
    LeadRouterConnection,
    MetaAdsConnection,
    ProviderConnection,
    TikTokAdsConnection,
)

_RLS_INIT_LOCK = threading.Lock()
_RLS_READY_BINDS: set[int] = set()


def ensure_connections_rls(db: Session) -> None:
    """Provision PostgreSQL RLS roles and forced policies once per database engine."""
    bind = db.get_bind()
    if getattr(bind.dialect, "name", "") != "postgresql":
        return
    bind_id = id(bind)
    if bind_id in _RLS_READY_BINDS:
        return
    with _RLS_INIT_LOCK:
        if bind_id in _RLS_READY_BINDS:
            return
        if isinstance(bind, Engine):
            with bind.begin() as conn:
                ensure_rls_foundation(conn)
            _RLS_READY_BINDS.add(bind_id)


def connections_rls_guard(db: Session = Depends(get_db)) -> Iterator[None]:
    """Ensure RLS readiness before route dependencies and clean transaction role state on exit."""
    ensure_connections_rls(db)
    try:
        yield
    except Exception:
        if db.in_transaction():
            db.rollback()
        raise
    finally:
        if db.in_transaction():
            db.execute(text("RESET ROLE"))
            db.execute(
                text("SELECT set_config('app.current_workspace_id', '', true)")
            )


def resolve_oauth_callback_workspace(
    db: Session,
    user_id: str,
    x_workspace_id: Optional[str] = None,
) -> str:
    """Resolve and activate workspace RLS for OAuth callback persistence."""
    ensure_connections_rls(db)
    if x_workspace_id and x_workspace_id.strip():
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise HTTPException(status_code=404, detail="Resource not found.")
        ctx = resolve_and_activate_workspace(db, user, x_workspace_id)
        return ctx.workspace_id
    return activate_workspace_rls(db, DEFAULT_WORKSPACE_ID)


def verify_connection_exists(
    db: Session,
    workspace_id: str,
    platform: str,
    connection_id: str,
) -> bool:
    """Verify whether a connection exists within the given workspace for cross-slice callers."""
    ws_id = require_workspace_id(workspace_id)
    conn_id = str(connection_id or "").strip()
    if not conn_id:
        return False

    platform_key = str(platform or "").strip().lower().replace("_", "-")
    if platform_key in {"meta", "facebook", "meta-ads"}:
        row = (
            with_workspace(db.query(MetaAdsConnection), ws_id, MetaAdsConnection)
            .filter(MetaAdsConnection.id == conn_id)
            .first()
        )
        return row is not None

    if platform_key in {"google", "google-ads"}:
        row = (
            with_workspace(db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
            .filter(GoogleAdsConnection.id == conn_id)
            .first()
        )
        return row is not None

    if platform_key in {"tiktok", "tiktok-ads"}:
        row = (
            with_workspace(db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
            .filter(TikTokAdsConnection.id == conn_id)
            .first()
        )
        return row is not None

    if platform_key in {"leadrouter", "lead-router"}:
        row = (
            with_workspace(db.query(LeadRouterConnection), ws_id, LeadRouterConnection)
            .filter(LeadRouterConnection.id == conn_id)
            .first()
        )
        return row is not None

    if platform_key in {"provider", "gemini", "fal", "kie"}:
        row = (
            db.query(ProviderConnection)
            .filter(ProviderConnection.provider == conn_id)
            .first()
        )
        return row is not None

    raise ValueError(f"Unsupported connection platform: {platform!r}")
