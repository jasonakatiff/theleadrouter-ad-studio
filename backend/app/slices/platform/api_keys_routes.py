"""Session-only self-service keys; every key stays bound to its issuing user."""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.deps import get_browser_user
from app.core.rate_limit import limiter
from app.database import get_db
from app.schemas.platform import Pagination, PlatformError

from .models import ApiKey, User
from .service import (
    MAX_ACTIVE_KEYS,
    create_user_api_key,
    get_owned_key as owned_key,
    iso_utc as iso,
    serialize_public_key as public_key,
)
from .settings_route import SettingsRoute

router = APIRouter(
    route_class=SettingsRoute,
    responses={code: {"model": PlatformError} for code in (401, 403, 404, 409, 422)},
)


class KeyName(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80, strict=True)


class KeyCreate(KeyName):
    access: Literal["read", "write", "telemetry"] = "read"
    expiresInDays: int = Field(default=90, ge=1, le=365, strict=True)


class KeyMetadata(BaseModel):
    id: UUID
    name: str
    prefix: str | None
    scopes: list[str]
    createdAt: datetime | None
    lastUsedAt: datetime | None
    expiresAt: datetime | None
    revokedAt: datetime | None


class KeyResult(BaseModel):
    data: KeyMetadata


class KeyCreated(KeyResult):
    apiKey: str = Field(
        description="Plaintext shown only in this response. Store securely; it cannot be retrieved later."
    )


class KeyList(BaseModel):
    data: list[KeyMetadata]
    pagination: Pagination


@router.get("", response_model=KeyList)
def list_keys(
    response: Response,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_browser_user),
):
    response.headers["Cache-Control"] = "no-store"
    query = db.query(ApiKey).filter(ApiKey.created_by_user_id == user.id)
    total = query.count()
    rows = (
        query.order_by(ApiKey.created_at.desc(), ApiKey.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "data": [public_key(row) for row in rows],
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": offset + len(rows) < total,
        },
    }


@router.post("", status_code=201, response_model=KeyCreated)
@limiter.limit("20/hour")
def create_key(
    request: Request,
    response: Response,
    body: KeyCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_browser_user),
):
    response.headers["Cache-Control"] = "no-store"
    return create_user_api_key(db, user, body)


@router.patch("/{key_id}", response_model=KeyResult)
def rename_key(
    key_id: UUID,
    body: KeyName,
    db: Session = Depends(get_db),
    user: User = Depends(get_browser_user),
):
    key = owned_key(db, user, key_id)
    key.name = body.name
    db.commit()
    db.refresh(key)
    return {"data": public_key(key)}


@router.delete("/{key_id}", response_model=KeyResult)
def revoke_key(
    key_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_browser_user),
):
    key = owned_key(db, user, key_id)
    if key.revoked_at is None:
        key.revoked_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(key)
    return {"data": public_key(key)}
