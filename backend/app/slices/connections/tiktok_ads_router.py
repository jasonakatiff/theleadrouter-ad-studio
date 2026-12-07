"""TikTok Marketing API OAuth, workspace-scoped reporting, and guarded campaign creation."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import require_permission
from app.core.oauth_state import (
    create_oauth_state,
    get_oauth_state_cookie_name,
    set_oauth_state_cookie,
    verify_oauth_state_with_workspace,
)
from app.core.token_encryption import encrypt_token
from app.database import get_db
from app.services.tiktok_ads_service import (
    TikTokAdsApiError,
    TikTokAdsNotConfigured,
    build_oauth_url,
    create_campaign as create_tiktok_campaign,
    exchange_code_for_tokens,
    get_campaign_performance,
    get_valid_access_token,
)
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception

from .models import TikTokAdsConnection
from .service import connections_rls_guard, resolve_oauth_callback_workspace

router = APIRouter(dependencies=[Depends(connections_rls_guard)])
PROVIDER = "tiktok-ads"


class CreateCampaignRequest(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    daily_budget: float = Field(gt=0)
    confirm: bool = False


class SelectAdvertiserRequest(BaseModel):
    advertiser_id: str


def _require_configured() -> None:
    if not settings.tiktok_ads_enabled:
        raise HTTPException(
            status_code=503,
            detail="TikTok Ads is not configured. Complete TikTok developer app onboarding first.",
        )


def _require_confirmed(confirm: bool) -> None:
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="This action requires explicit confirmation. Set confirm=true after showing a preview.",
        )


def _active_connection(
    db: Session,
    workspace_id: str,
    user_id: str,
) -> TikTokAdsConnection:
    ws_id = require_workspace_id(workspace_id)
    connection = (
        with_workspace(db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
        .filter(
            TikTokAdsConnection.user_id == user_id,
            TikTokAdsConnection.is_active.is_(True),
        )
        .first()
    )
    if not connection:
        raise HTTPException(
            status_code=404,
            detail="No connected TikTok Ads advertiser. Connect one first.",
        )
    return connection


def _date_range(preset: str) -> tuple[str, str]:
    end = date.today()
    if preset == "today":
        start = end
    elif preset == "yesterday":
        start = end = end - timedelta(days=1)
    elif preset == "last_90d":
        start = end - timedelta(days=89)
    elif preset == "last_7d":
        start = end - timedelta(days=6)
    elif preset == "last_14d":
        start = end - timedelta(days=13)
    elif preset == "this_month":
        start = end.replace(day=1)
    elif preset == "last_month":
        start = end.replace(day=1) - timedelta(days=1)
        start = start.replace(day=1)
        end = end.replace(day=1) - timedelta(days=1)
    else:
        start = end - timedelta(days=29)
    return start.isoformat(), end.isoformat()


@router.get("/oauth/start")
async def oauth_start(
    request: Request,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    _require_configured()
    state = create_oauth_state(
        getattr(ctx.user, "id"), PROVIDER, workspace_id=ctx.workspace_id
    )
    set_oauth_state_cookie(response, state, secure=request.url.scheme == "https")
    return {"oauth_url": build_oauth_url(settings.TIKTOK_ADS_OAUTH_REDIRECT_URI, state)}


@router.get("/oauth/callback")
async def oauth_callback(
    request: Request,
    auth_code: Optional[str] = None,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    db: Session = Depends(get_db),
):
    if error:
        raise HTTPException(status_code=400, detail=f"TikTok OAuth error: {error}")
    authorization_code = auth_code or code
    if not authorization_code or not state:
        raise HTTPException(status_code=400, detail="Missing TikTok OAuth authorization code or state")
    cookie = request.cookies.get(get_oauth_state_cookie_name())
    if not cookie:
        raise HTTPException(status_code=400, detail="Missing OAuth state cookie")
    if cookie != state:
        raise HTTPException(status_code=400, detail="OAuth state mismatch between cookie and callback parameter")
    try:
        user_id, state_ws_id = verify_oauth_state_with_workspace(state, PROVIDER)
        tokens = await exchange_code_for_tokens(authorization_code)
    except (ValueError, TikTokAdsApiError) as exc:
        capture_exception(exc, "tiktok_ads.oauth_callback")
        raise HTTPException(status_code=400, detail=str(exc))

    advertiser_ids = tokens.get("advertiser_ids") or tokens.get("advertiser_id") or []
    if isinstance(advertiser_ids, str):
        advertiser_ids = [advertiser_ids]
    advertiser_ids = [str(a) for a in advertiser_ids if str(a)]
    if not advertiser_ids or not tokens.get("refresh_token") or not tokens.get("access_token"):
        raise HTTPException(status_code=400, detail="TikTok OAuth did not return an advertiser and renewable tokens.")

    ws_id = require_workspace_id(
        resolve_oauth_callback_workspace(db, user_id, x_workspace_id or state_ws_id)
    )
    select_required = len(advertiser_ids) > 1
    values = {
        "encrypted_refresh_token": encrypt_token(tokens["refresh_token"]),
        "encrypted_access_token": encrypt_token(tokens["access_token"]),
    }
    with_workspace(db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection).filter(
        TikTokAdsConnection.user_id == user_id
    ).update({"is_active": False}, synchronize_session="fetch")

    for advertiser_id in advertiser_ids:
        connection = (
            with_workspace(db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
            .filter(
                TikTokAdsConnection.user_id == user_id,
                TikTokAdsConnection.advertiser_id == advertiser_id,
            )
            .first()
        )
        if connection:
            for key, value in values.items():
                setattr(connection, key, value)
            connection.is_active = not select_required
        else:
            db.add(
                TikTokAdsConnection(
                    workspace_id=ws_id,
                    user_id=user_id,
                    advertiser_id=advertiser_id,
                    is_active=not select_required,
                    **values,
                )
            )
    db.commit()
    query = "select=1" if select_required else "connected=1"
    return RedirectResponse(url=f"{settings.FRONTEND_URL.rstrip('/')}/tiktok-ads?{query}")


@router.get("/connection")
def connection_status(ctx: WorkspaceContext = Depends(get_workspace_context)):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connection = (
        with_workspace(ctx.db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
        .filter(
            TikTokAdsConnection.user_id == user_id,
            TikTokAdsConnection.is_active.is_(True),
        )
        .first()
    )
    if not connection:
        return {"connected": False}
    return {
        "connected": True,
        "advertiser_id": connection.advertiser_id,
        "account_name": connection.account_name,
        "connected_at": connection.created_at.isoformat() if connection.created_at else None,
    }


@router.get("/connections")
def list_connections(ctx: WorkspaceContext = Depends(get_workspace_context)) -> dict:
    """All TikTok advertisers authorized by this user in the active workspace."""
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connections = (
        with_workspace(ctx.db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
        .filter(TikTokAdsConnection.user_id == user_id)
        .order_by(TikTokAdsConnection.advertiser_id)
        .all()
    )
    return {
        "connections": [
            {
                "advertiser_id": connection.advertiser_id,
                "account_name": connection.account_name,
                "selected": connection.is_active,
            }
            for connection in connections
        ]
    }


@router.post("/connection/select")
def select_connection(
    body: SelectAdvertiserRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
) -> dict:
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connection = (
        with_workspace(ctx.db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection)
        .filter(
            TikTokAdsConnection.user_id == user_id,
            TikTokAdsConnection.advertiser_id == body.advertiser_id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="TikTok advertiser is not available for this user.",
        )
    with_workspace(ctx.db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection).filter(
        TikTokAdsConnection.user_id == user_id
    ).update({"is_active": False}, synchronize_session="fetch")
    connection.is_active = True
    ctx.db.flush()
    payload = {
        "connected": True,
        "advertiser_id": connection.advertiser_id,
        "account_name": connection.account_name,
        "connected_at": connection.created_at.isoformat() if connection.created_at else None,
    }
    ctx.db.commit()
    return payload


@router.delete("/connection")
def disconnect_connection(ctx: WorkspaceContext = Depends(get_workspace_context)):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    with_workspace(ctx.db.query(TikTokAdsConnection), ws_id, TikTokAdsConnection).filter(
        TikTokAdsConnection.user_id == user_id
    ).update({"is_active": False}, synchronize_session="fetch")
    ctx.db.commit()
    return {"message": "Disconnected"}


@router.get("/campaigns")
async def campaigns(
    date_preset: str = "last_30d",
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    _require_configured()
    connection = _active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    try:
        token = await get_valid_access_token(ctx.db, connection)
        start, end = _date_range(date_preset)
        rows = await get_campaign_performance(token, connection.advertiser_id, start, end)
    except (TikTokAdsApiError, TikTokAdsNotConfigured) as exc:
        capture_exception(exc, "tiktok_ads.campaigns")
        raise HTTPException(status_code=502, detail=str(exc))
    return {"advertiser_id": connection.advertiser_id, "campaigns": rows}


@router.post("/campaigns", status_code=status.HTTP_201_CREATED)
async def create_campaign(
    body: CreateCampaignRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _perm: User = Depends(require_permission("campaigns:write")),
):
    _require_confirmed(body.confirm)
    connection = _active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    _require_configured()
    try:
        token = await get_valid_access_token(ctx.db, connection)
        return await create_tiktok_campaign(
            token,
            connection.advertiser_id,
            body.name,
            body.daily_budget,
        )
    except (TikTokAdsApiError, TikTokAdsNotConfigured) as exc:
        capture_exception(exc, "tiktok_ads.create_campaign")
        raise HTTPException(status_code=502, detail=str(exc))
