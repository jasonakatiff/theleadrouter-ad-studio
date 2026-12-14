"""Additive workspace account APIs; legacy provider routes retain their contracts."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_active_user
from app.database import get_db
from app.services.account_sync import (
    enqueue_sync,
    job_payload,
    lock_workspace,
    read_snapshot,
)
from app.services.meta_connection import personal_meta_connection
from app.services.workspace_access import (
    account_access,
    audit,
    membership,
    missing,
)
from app.slices.connections import AccountSyncJob, MetaAdsConnection

from .models import User, Workspace, WorkspaceMembership
from .service import (
    create_new_workspace,
    list_authorized_workspace_connections,
    list_grants_for_workspace_account,
    list_managed_workspace_accounts,
    list_workspace_audit_page,
    paginate_workspace_query as page,
    reconnect_meta_workspace_account,
    register_meta_workspace_connection,
    serialize_person as person_payload,
    serialize_workspace as workspace_payload,
    serialize_workspace_connection as connection_payload,
    upsert_account_grant,
)
from .settings_route import SettingsRoute

router = APIRouter(route_class=SettingsRoute)


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class WorkspaceRequest(StrictRequest):
    name: str = Field(min_length=1, max_length=120, strict=True)


class MemberRequest(StrictRequest):
    role: Literal["viewer", "creative_editor", "buyer", "publisher", "admin"]
    is_active: bool = Field(default=True, strict=True)


class GrantRequest(StrictRequest):
    can_sync: bool = Field(default=False, strict=True)
    is_active: bool = Field(default=True, strict=True)


class ConnectionRequest(StrictRequest):
    meta_connection_id: UUID


class SyncRequest(StrictRequest):
    resource: Literal["campaigns"] = "campaigns"


@router.get("/meta-connections")
def personal_connections(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    query = (
        db.query(MetaAdsConnection)
        .filter_by(user_id=user.id)
        .order_by(MetaAdsConnection.created_at, MetaAdsConnection.id)
    )
    return page(
        query,
        limit,
        offset,
        lambda row: {
            "id": row.id,
            "selected": row.is_active,
            **personal_meta_connection(row)[0],
        },
    )


@router.post("/workspaces", status_code=201)
def create_workspace(
    body: WorkspaceRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return create_new_workspace(db, user, body.name)


@router.get("/workspaces")
def list_workspaces(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    query = (
        db.query(Workspace, WorkspaceMembership.role)
        .join(WorkspaceMembership)
        .filter(
            WorkspaceMembership.user_id == user.id,
            WorkspaceMembership.is_active.is_(True),
            Workspace.is_active.is_(True),
        )
        .order_by(Workspace.created_at, Workspace.id)
    )
    return page(query, limit, offset, lambda row: workspace_payload(row[0], row[1]))


@router.get("/workspaces/{workspace_id}/members")
def list_members(
    workspace_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    membership(db, str(workspace_id), user.id, admin=True)
    query = (
        db.query(WorkspaceMembership, User)
        .join(User, User.id == WorkspaceMembership.user_id)
        .filter(WorkspaceMembership.workspace_id == str(workspace_id))
        .order_by(User.email, User.id)
    )
    return page(
        query,
        limit,
        offset,
        lambda row: {
            **person_payload(row[1]),
            "role": row[0].role,
            "is_active": row[0].is_active,
            "user_active": row[1].is_active,
        },
    )


@router.get("/workspaces/{workspace_id}/member-candidates")
def member_candidates(
    workspace_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    membership(db, str(workspace_id), user.id, admin=True)
    if not user.is_superuser:
        raise HTTPException(
            403, "Application superuser access required to browse users."
        )
    query = db.query(User).filter_by(is_active=True).order_by(User.email, User.id)
    return page(query, limit, offset, person_payload)


@router.get("/workspaces/{workspace_id}/managed-connections")
def managed_connections(
    workspace_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return list_managed_workspace_accounts(
        db, str(workspace_id), user.id, limit, offset
    )


@router.get("/workspaces/{workspace_id}/accounts/{account_id}/grants")
def list_account_grants(
    workspace_id: UUID,
    account_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return list_grants_for_workspace_account(
        db, str(workspace_id), str(account_id), user.id, limit, offset
    )


@router.put("/workspaces/{workspace_id}/members/{user_id}")
def put_member(
    workspace_id: UUID,
    user_id: UUID,
    body: MemberRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    ws_id, target_user_id = str(workspace_id), str(user_id)
    lock_workspace(db, ws_id)
    membership(db, ws_id, user.id, admin=True)
    target = db.get(User, target_user_id)
    if target is None or (body.is_active and not target.is_active):
        missing()
    row = db.get(WorkspaceMembership, (ws_id, target_user_id))
    if (
        row
        and row.is_active
        and row.role == "admin"
        and (not body.is_active or body.role != "admin")
    ):
        admins = (
            db.query(WorkspaceMembership)
            .filter_by(workspace_id=ws_id, role="admin", is_active=True)
            .count()
        )
        if admins == 1:
            raise HTTPException(
                409, "Keep at least one active workspace administrator."
            )
    if row is None:
        row = WorkspaceMembership(
            workspace_id=ws_id,
            user_id=target_user_id,
            role=body.role,
            is_active=body.is_active,
            version=1,
        )
        db.add(row)
    elif row.role != body.role or row.is_active != body.is_active:
        row.version += 1
        row.role, row.is_active = body.role, body.is_active
    audit(
        db,
        ws_id,
        user.id,
        "member.updated",
        target_user_id,
        role=body.role,
        is_active=body.is_active,
    )
    result = {
        "user_id": target_user_id,
        "workspace_id": ws_id,
        "role": row.role,
        "is_active": row.is_active,
        "version": row.version,
    }
    db.commit()
    return result


@router.put("/workspaces/{workspace_id}/accounts/{account_id}/grants/{user_id}")
def put_account_grant(
    workspace_id: UUID,
    account_id: UUID,
    user_id: UUID,
    body: GrantRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return upsert_account_grant(
        db,
        str(workspace_id),
        str(account_id),
        str(user_id),
        user.id,
        body.can_sync,
        body.is_active,
    )


@router.post("/workspaces/{workspace_id}/connections", status_code=201)
def register_connection(
    workspace_id: UUID,
    body: ConnectionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return register_meta_workspace_connection(
        db, str(workspace_id), user.id, str(body.meta_connection_id)
    )


@router.get("/workspaces/{workspace_id}/connections")
def list_connections(
    workspace_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return list_authorized_workspace_connections(
        db, str(workspace_id), user.id, limit, offset
    )


@router.put("/workspaces/{workspace_id}/connections/{account_id}")
def reconnect_account(
    workspace_id: UUID,
    account_id: UUID,
    body: ConnectionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return reconnect_meta_workspace_account(
        db,
        str(workspace_id),
        str(account_id),
        user.id,
        str(body.meta_connection_id),
    )


@router.get("/workspaces/{workspace_id}/audit")
def list_audit(
    workspace_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return list_workspace_audit_page(db, str(workspace_id), user.id, limit, offset)


@router.post("/accounts/{account_id}/sync", status_code=202)
def request_sync(
    account_id: UUID,
    body: SyncRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return enqueue_sync(db, str(account_id), user.id)


@router.get("/accounts/{account_id}/snapshot")
def account_snapshot(
    account_id: UUID,
    resource: Literal["campaigns"] = "campaigns",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return read_snapshot(db, str(account_id), user.id, limit, offset)


@router.get("/sync-jobs/{job_id}")
def sync_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    job = db.get(AccountSyncJob, str(job_id))
    if job is None:
        missing()
    account_access(db, job.account_id, user.id)
    return job_payload(job)
