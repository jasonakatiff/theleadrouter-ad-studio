"""Domain services and RLS-scoped helpers for the platform vertical slice."""

from datetime import datetime, timedelta, timezone
import secrets
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.deps import _hash_api_key
from app.core.installation import InstallationError
from app.core.rate_limit import (
    check_login_account_rate_limit,
    clear_failed_logins,
    record_failed_login,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_password_hash,
    hash_refresh_token,
    verify_password,
)
from app.core.workspace_config import SYNC_ROLES
from app.schemas.auth import Token
from app.services.account_sync import iso as sync_iso, lock_workspace
from app.services.installation import setup_state
from app.services.meta_connection import personal_meta_connection
from app.services.workspace_access import (
    account_credential,
    audit,
    membership,
    missing,
)
from app.slices.connections import MetaAdsConnection
from app.slices.rls import activate_workspace_rls
from app.slices.workspace_scope import require_workspace_id, with_workspace

from .models import (
    ApiKey,
    InstallationState,
    RefreshToken,
    Role,
    User,
    Workspace,
    WorkspaceAccount,
    WorkspaceAccountGrant,
    WorkspaceAuditEvent,
    WorkspaceMembership,
)

MAX_ACTIVE_KEYS = 20


def iso_utc(value):
    return value.astimezone(timezone.utc).isoformat() if value else None


def issue_user_tokens(db: Session, user: User) -> Token:
    access_token = create_access_token(data={"sub": user.id})
    refresh_token_str, expires_at = create_refresh_token()
    refresh_token_obj = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(refresh_token_str),
        expires_at=expires_at,
    )
    db.add(refresh_token_obj)
    db.commit()
    return Token(access_token=access_token, refresh_token=refresh_token_str)


def authenticate_and_issue_tokens(db: Session, email: str, password: str) -> Token:
    check_login_account_rate_limit(email)
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.hashed_password):
        record_failed_login(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        record_failed_login(email)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )
    clear_failed_logins(email)
    return issue_user_tokens(db, user)


def register_new_user(db: Session, current_user: User, user_data) -> User:
    if not current_user.is_superuser and not current_user.has_role("admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can create new users",
        )
    existing_user = db.query(User).filter(User.email == user_data.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )
    new_user = User(
        email=user_data.email,
        hashed_password=get_password_hash(user_data.password),
        name=user_data.name,
    )
    viewer_role = db.query(Role).filter(Role.name == "viewer").first()
    if viewer_role:
        new_user.roles.append(viewer_role)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


def rotate_user_refresh_token(db: Session, raw_refresh_token: str) -> Token:
    refresh_token_obj = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == hash_refresh_token(raw_refresh_token))
        .first()
    )
    if not refresh_token_obj:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )
    if refresh_token_obj.expires_at < datetime.now(timezone.utc):
        db.delete(refresh_token_obj)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired",
        )
    user = db.query(User).filter(User.id == refresh_token_obj.user_id).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )
    db.delete(refresh_token_obj)
    return issue_user_tokens(db, user)


def serialize_public_key(key: ApiKey) -> dict:
    return {
        "id": key.id,
        "name": key.name,
        "prefix": key.key_prefix,
        "scopes": key.scopes,
        "createdAt": iso_utc(key.created_at),
        "lastUsedAt": iso_utc(key.last_used_at),
        "expiresAt": iso_utc(key.expires_at),
        "revokedAt": iso_utc(key.revoked_at),
    }


def get_owned_key(db: Session, user: User, key_id) -> ApiKey:
    row = (
        db.query(ApiKey)
        .filter(ApiKey.id == str(key_id), ApiKey.created_by_user_id == user.id)
        .first()
    )
    if row is None:
        raise HTTPException(404, "API key not found")
    return row


def create_user_api_key(db: Session, user: User, body) -> dict:
    db.query(User).filter(User.id == user.id).with_for_update().one()
    if body.access == "telemetry" and not user.has_role("admin"):
        raise HTTPException(
            403, "Administrator access is required for diagnostics keys"
        )
    now = datetime.now(timezone.utc)
    active = (
        db.query(ApiKey)
        .filter(
            ApiKey.created_by_user_id == user.id,
            ApiKey.revoked_at.is_(None),
            or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
        )
        .count()
    )
    if active >= MAX_ACTIVE_KEYS:
        raise HTTPException(
            409, "Revoke an unused key before creating another. Limit: 20 active keys."
        )
    raw = "bw_live_" + secrets.token_urlsafe(32)
    scopes = (
        ["telemetry:read", "feedback:write"]
        if body.access == "telemetry"
        else ["platform:read"]
        + (["platform:write"] if body.access == "write" else [])
    )
    key = ApiKey(
        name=body.name,
        key_hash=_hash_api_key(raw),
        key_prefix=raw[:16],
        scopes=scopes,
        created_by_user_id=user.id,
        expires_at=now + timedelta(days=body.expiresInDays),
    )
    db.add(key)
    db.commit()
    db.refresh(key)
    return {"data": serialize_public_key(key), "apiKey": raw}


def can_manage_installation(user: User) -> bool:
    return bool(user.is_superuser or user.has_role("admin"))


def update_installation_setup_state(db: Session, step: str, status_value: str) -> dict:
    state = db.get(InstallationState, 1)
    if state is None or not state.initialized:
        raise InstallationError(
            "installation_not_initialized",
            "Installation startup has not finished. Contact the installation owner.",
            503,
        )
    state.setup_status = status_value
    state.setup_step = step
    db.commit()
    return setup_state(db, True)


def paginate_workspace_query(query, limit: int, offset: int, serialize):
    total = query.count()
    rows = query.offset(offset).limit(limit).all()
    return {
        "data": [serialize(row) for row in rows],
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": offset + limit < total,
        },
    }


def serialize_workspace(row: Workspace, role: str = "admin") -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "role": role,
        "created_at": sync_iso(row.created_at),
    }


def serialize_person(user: User) -> dict:
    return {"user_id": user.id, "name": user.name, "email": user.email}


def serialize_workspace_connection(
    db: Session, account: WorkspaceAccount, can_sync: bool = False
) -> dict:
    try:
        account_credential(db, account)
        state = "connected"
    except HTTPException:
        state = "unavailable"
    connection = (
        db.get(MetaAdsConnection, account.meta_connection_id)
        if account.meta_connection_id
        else None
    )
    return {
        "id": account.id,
        "workspace_id": account.workspace_id,
        "provider": account.provider,
        "external_account_id": account.external_account_id,
        "account_name": connection.account_name if connection else None,
        "can_sync": can_sync,
        "state": state,
        "created_at": sync_iso(account.created_at),
    }


def query_workspace_accounts_rls(
    db: Session, workspace_id: str
) -> list[WorkspaceAccount]:
    ws_id = activate_workspace_rls(db, workspace_id)
    stmt = with_workspace(
        select(WorkspaceAccount), ws_id, WorkspaceAccount
    ).order_by(WorkspaceAccount.created_at, WorkspaceAccount.id)
    return list(db.scalars(stmt))


def query_workspace_audit_events_rls(
    db: Session, workspace_id: str
) -> list[WorkspaceAuditEvent]:
    ws_id = activate_workspace_rls(db, workspace_id)
    stmt = with_workspace(
        select(WorkspaceAuditEvent), ws_id, WorkspaceAuditEvent
    ).order_by(WorkspaceAuditEvent.created_at, WorkspaceAuditEvent.id)
    return list(db.scalars(stmt))


def create_new_workspace(db: Session, user: User, name: str) -> dict:
    if not user.has_role("admin"):
        raise HTTPException(403, "Administrator access required to create a workspace.")
    ws_id = require_workspace_id(str(uuid4()))
    workspace = Workspace(id=ws_id, name=name)
    db.add(workspace)
    db.flush()
    db.add(
        WorkspaceMembership(workspace_id=ws_id, user_id=user.id, role="admin")
    )
    audit(db, ws_id, user.id, "workspace.created", ws_id)
    db.flush()
    result = serialize_workspace(workspace)
    db.commit()
    return result


def list_managed_workspace_accounts(
    db: Session, workspace_id: str, user_id: str, limit: int, offset: int
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    membership(db, ws_id, user_id, admin=True)
    query = (
        with_workspace(db.query(WorkspaceAccount), ws_id, WorkspaceAccount)
        .filter(WorkspaceAccount.is_active.is_(True))
        .order_by(WorkspaceAccount.created_at, WorkspaceAccount.id)
    )
    return paginate_workspace_query(
        query, limit, offset, lambda row: serialize_workspace_connection(db, row)
    )


def list_grants_for_workspace_account(
    db: Session,
    workspace_id: str,
    account_id: str,
    user_id: str,
    limit: int,
    offset: int,
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    membership(db, ws_id, user_id, admin=True)
    account = (
        with_workspace(db.query(WorkspaceAccount), ws_id, WorkspaceAccount)
        .filter(WorkspaceAccount.id == account_id, WorkspaceAccount.is_active.is_(True))
        .first()
    )
    if account is None:
        missing()
    query = (
        db.query(WorkspaceMembership, User, WorkspaceAccountGrant)
        .join(User, User.id == WorkspaceMembership.user_id)
        .outerjoin(
            WorkspaceAccountGrant,
            and_(
                WorkspaceAccountGrant.workspace_id == WorkspaceMembership.workspace_id,
                WorkspaceAccountGrant.user_id == WorkspaceMembership.user_id,
                WorkspaceAccountGrant.account_id == account_id,
            ),
        )
        .filter(WorkspaceMembership.workspace_id == ws_id)
        .order_by(User.email, User.id)
    )
    return paginate_workspace_query(
        query,
        limit,
        offset,
        lambda row: {
            **serialize_person(row[1]),
            "role": row[0].role,
            "member_active": row[0].is_active,
            "user_active": row[1].is_active,
            "is_active": bool(row[2] and row[2].is_active),
            "can_sync": bool(row[2] and row[2].can_sync),
        },
    )


def upsert_account_grant(
    db: Session,
    workspace_id: str,
    account_id: str,
    target_user_id: str,
    actor_user_id: str,
    can_sync: bool,
    is_active: bool,
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    lock_workspace(db, ws_id)
    membership(db, ws_id, actor_user_id, admin=True)
    account = (
        with_workspace(db.query(WorkspaceAccount), ws_id, WorkspaceAccount)
        .filter(WorkspaceAccount.id == account_id, WorkspaceAccount.is_active.is_(True))
        .first()
    )
    target = db.get(WorkspaceMembership, (ws_id, target_user_id))
    if account is None or target is None or (is_active and not target.is_active):
        missing()
    row = (
        with_workspace(db.query(WorkspaceAccountGrant), ws_id, WorkspaceAccountGrant)
        .filter(
            WorkspaceAccountGrant.account_id == account_id,
            WorkspaceAccountGrant.user_id == target_user_id,
        )
        .first()
    )
    if row is None:
        row = WorkspaceAccountGrant(
            workspace_id=ws_id,
            account_id=account_id,
            user_id=target_user_id,
            can_sync=can_sync,
            is_active=is_active,
            version=1,
        )
        db.add(row)
    elif row.can_sync != can_sync or row.is_active != is_active:
        row.version += 1
        row.can_sync, row.is_active = can_sync, is_active
    audit(
        db,
        ws_id,
        actor_user_id,
        "account.grant_updated",
        account_id,
        user_id=target_user_id,
        can_sync=can_sync,
        is_active=is_active,
    )
    result = {
        "workspace_id": ws_id,
        "account_id": account_id,
        "user_id": target_user_id,
        "can_sync": row.can_sync,
        "is_active": row.is_active,
        "version": row.version,
    }
    db.commit()
    return result


def register_meta_workspace_connection(
    db: Session, workspace_id: str, user_id: str, meta_connection_id: str
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    lock_workspace(db, ws_id)
    membership(db, ws_id, user_id, admin=True)
    connection = (
        db.query(MetaAdsConnection)
        .filter_by(id=meta_connection_id, user_id=user_id)
        .first()
    )
    if connection is None:
        missing()
    public, _token = personal_meta_connection(connection)
    if not public["connected"]:
        raise HTTPException(
            409, "Reconnect your personal Meta account before sharing it."
        )
    exists = (
        with_workspace(db.query(WorkspaceAccount), ws_id, WorkspaceAccount)
        .filter(
            WorkspaceAccount.provider == "meta",
            WorkspaceAccount.external_account_id == connection.ad_account_id,
        )
        .first()
    )
    if exists:
        raise HTTPException(409, "This account is already registered in the workspace.")
    account = WorkspaceAccount(
        id=str(uuid4()),
        workspace_id=ws_id,
        provider="meta",
        external_account_id=connection.ad_account_id,
        meta_connection_id=connection.id,
    )
    db.add(account)
    db.flush()
    db.add(
        WorkspaceAccountGrant(
            workspace_id=ws_id,
            account_id=account.id,
            user_id=user_id,
            can_sync=True,
        )
    )
    audit(db, ws_id, user_id, "account.registered", account.id, provider="meta")
    db.flush()
    result = serialize_workspace_connection(db, account, can_sync=True)
    db.commit()
    return result


def list_authorized_workspace_connections(
    db: Session, workspace_id: str, user_id: str, limit: int, offset: int
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    member = membership(db, ws_id, user_id)
    query = (
        with_workspace(
            db.query(WorkspaceAccount, WorkspaceAccountGrant.can_sync),
            ws_id,
            WorkspaceAccount,
            WorkspaceAccountGrant,
        )
        .join(WorkspaceAccountGrant)
        .filter(
            WorkspaceAccount.is_active.is_(True),
            WorkspaceAccountGrant.user_id == user_id,
            WorkspaceAccountGrant.is_active.is_(True),
        )
        .order_by(WorkspaceAccount.created_at, WorkspaceAccount.id)
    )
    return paginate_workspace_query(
        query,
        limit,
        offset,
        lambda row: serialize_workspace_connection(
            db, row[0], can_sync=member.role in SYNC_ROLES and row[1]
        ),
    )


def reconnect_meta_workspace_account(
    db: Session,
    workspace_id: str,
    account_id: str,
    user_id: str,
    meta_connection_id: str,
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    lock_workspace(db, ws_id)
    membership(db, ws_id, user_id, admin=True)
    account = (
        with_workspace(db.query(WorkspaceAccount), ws_id, WorkspaceAccount)
        .filter(WorkspaceAccount.id == account_id, WorkspaceAccount.is_active.is_(True))
        .first()
    )
    connection = (
        db.query(MetaAdsConnection)
        .filter_by(id=meta_connection_id, user_id=user_id)
        .first()
    )
    if account is None or connection is None:
        missing()
    public, _token = personal_meta_connection(connection)
    if (
        not public["connected"]
        or account.external_account_id != connection.ad_account_id
    ):
        raise HTTPException(
            409, "Choose a usable personal connection for the same Meta account."
        )
    account.meta_connection_id = connection.id
    audit(db, ws_id, user_id, "account.reconnected", account.id, provider="meta")
    db.flush()
    result = serialize_workspace_connection(db, account)
    db.commit()
    return result


def list_workspace_audit_page(
    db: Session, workspace_id: str, user_id: str, limit: int, offset: int
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    membership(db, ws_id, user_id, admin=True)
    query = with_workspace(
        db.query(WorkspaceAuditEvent), ws_id, WorkspaceAuditEvent
    ).order_by(WorkspaceAuditEvent.created_at, WorkspaceAuditEvent.id)
    return paginate_workspace_query(
        query,
        limit,
        offset,
        lambda row: {
            "id": row.id,
            "actor_user_id": row.actor_user_id,
            "action": row.action,
            "resource_id": row.resource_id,
            "details": row.details,
            "created_at": sync_iso(row.created_at),
        },
    )
