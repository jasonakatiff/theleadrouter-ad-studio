"""FastAPI dependency binding authenticated requests to an RLS-enforced workspace."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deps import get_current_active_user
from app.database import get_db
from app.slices.rls import activate_workspace_rls, clear_rls_context

DEFAULT_WORKSPACE_ID = "default"


@dataclass(frozen=True)
class WorkspaceContext:
    db: Session
    workspace_id: str
    user: object
    role: str


def resolve_and_activate_workspace(
    db: Session,
    user: object,
    workspace_id_header: Optional[str] = None,
) -> WorkspaceContext:
    """Verify workspace membership when X-Workspace-ID is supplied and activate Postgres RLS."""
    if workspace_id_header and workspace_id_header.strip():
        requested = workspace_id_header.strip()
        if requested != DEFAULT_WORKSPACE_ID:
            row = db.execute(
                text(
                    """
                    SELECT wm.role
                    FROM workspace_memberships wm
                    JOIN workspaces w ON w.id = wm.workspace_id
                    WHERE wm.workspace_id = :ws_id
                      AND wm.user_id = :user_id
                      AND wm.is_active = true
                      AND w.is_active = true
                    """
                ),
                {"ws_id": requested, "user_id": getattr(user, "id")},
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Resource not found.")
            role = str(row[0])
            activate_workspace_rls(db, requested)
            return WorkspaceContext(db=db, workspace_id=requested, user=user, role=role)

    activate_workspace_rls(db, DEFAULT_WORKSPACE_ID)
    default_role = "admin" if getattr(user, "has_role", lambda _: False)("admin") else "member"
    return WorkspaceContext(
        db=db,
        workspace_id=DEFAULT_WORKSPACE_ID,
        user=user,
        role=default_role,
    )


async def get_workspace_context(
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    user: object = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AsyncIterator[WorkspaceContext]:
    """FastAPI dependency returning an RLS-activated WorkspaceContext across the request."""
    ctx = resolve_and_activate_workspace(db, user, x_workspace_id)
    try:
        yield ctx
    finally:
        clear_rls_context(db)
