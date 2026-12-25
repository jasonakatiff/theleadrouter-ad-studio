"""TikTok Marketing API OAuth, workspace-scoped reporting, and guarded campaign creation."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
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
from app.delivery import docs as delivery_docs
from app.delivery.mutations import (
    MAX_PG_BIGINT,
    abort_mutation_intent,
    begin_mutation_intent,
    commit_confirmed_mutation,
    confirm_mutation_intent,
    find_replayed_mutation_async,
    lock_mutation_object_async,
    mark_mutation_uncertain,
    mutation_fingerprint,
    parse_strict_minor_int,
    validate_budget_guardrails,
    validate_numeric_id,
)
from app.delivery.queue import utcnow
from app.services.tiktok_ads_service import (
    TikTokAdsApiError,
    TikTokAdsNotConfigured,
    build_oauth_url,
    create_campaign as create_tiktok_campaign,
    exchange_code_for_tokens,
    get_campaign_info,
    get_campaign_performance,
    get_valid_access_token,
    update_campaign_budget as update_tiktok_campaign_budget,
    update_campaign_status as update_tiktok_campaign_status,
)
from app.slices.delivery import DeliveryRoute, problem as delivery_problem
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
    if not advertiser_ids or not tokens.get("access_token"):
        raise HTTPException(status_code=400, detail="TikTok OAuth did not return an advertiser and access token.")

    ws_id = require_workspace_id(
        resolve_oauth_callback_workspace(db, user_id, x_workspace_id or state_ws_id)
    )
    select_required = len(advertiser_ids) > 1
    refresh_token = tokens.get("refresh_token")
    expires_in = tokens.get("expires_in")
    expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        if isinstance(expires_in, (int, float)) and expires_in > 0
        else None
    )
    values = {
        "encrypted_refresh_token": encrypt_token(refresh_token) if refresh_token else "",
        "encrypted_access_token": encrypt_token(tokens["access_token"]),
        "access_token_expires_at": expires_at,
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
    max_daily_budget = settings.MAX_DAILY_BUDGET_CENTS / 100.0
    if max_daily_budget > 0 and body.daily_budget > max_daily_budget:
        raise HTTPException(
            status_code=422,
            detail=f"Daily budget ({body.daily_budget}) exceeds server maximum ({max_daily_budget:.2f}).",
        )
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


class TikTokCampaignStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    advertiser_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    request_key: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("request_key", "reason")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned


class TikTokCampaignBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    advertiser_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    daily_budget_minor: StrictInt = Field(gt=0, le=MAX_PG_BIGINT)
    request_key: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=500)
    confirm_large_delta: StrictBool = False

    @field_validator("request_key", "reason")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned


class TikTokCampaignStatusResponse(BaseModel):
    object_type: Literal["campaign"]
    object_id: str
    advertiser_id: str
    previous_status: Optional[str]
    status: Literal["ACTIVE", "PAUSED"]
    operation_status: Literal["ENABLE", "DISABLE"]
    request_key: str
    replayed: bool
    updated_at: datetime


class TikTokCampaignBudgetResponse(BaseModel):
    object_type: Literal["campaign"]
    object_id: str
    advertiser_id: str
    previous_budget_minor: int
    daily_budget_minor: int
    request_key: str
    replayed: bool
    updated_at: datetime


TIKTOK_PARITY_ERROR_RESPONSES = {
    401: delivery_docs.ERROR_RESPONSES[401],
    403: delivery_docs.ERROR_RESPONSES[403],
    404: delivery_docs.NOT_FOUND[404],
    409: delivery_docs.CONFLICT[409],
    422: delivery_docs.ERROR_RESPONSES[422],
    502: {
        "model": delivery_docs.DeliveryError,
        "description": "TIKTOK_READ_FAILED / TIKTOK_WRITE_FAILED / TIKTOK_WRITE_UNKNOWN.",
    },
    503: {
        "model": delivery_docs.DeliveryError,
        "description": "PROVIDER_NOT_CONFIGURED: TikTok Ads credentials are not configured on this server.",
    },
}


def _resolve_tiktok_connection(
    db: Session, workspace_id: str, user_id: str, advertiser_id: Optional[str]
) -> TikTokAdsConnection:
    q = with_workspace(db.query(TikTokAdsConnection), workspace_id, TikTokAdsConnection).filter(
        TikTokAdsConnection.user_id == user_id,
        TikTokAdsConnection.is_active.is_(True),
    )
    if advertiser_id:
        conn = q.filter(TikTokAdsConnection.advertiser_id == advertiser_id.strip()).first()
    else:
        conn = q.first()
    if not conn:
        delivery_problem(404, "NOT_FOUND", "TikTok Ads advertiser account not found")
    return conn


agent_router = APIRouter(route_class=DeliveryRoute, dependencies=[Depends(connections_rls_guard)])


async def _mutate_tiktok_status(
    campaign_id: str,
    target_status: str,
    body: TikTokCampaignStatusRequest,
    db: Session,
    workspace_id: str,
    current_user: User,
) -> dict:
    safe_campaign_id = validate_numeric_id(campaign_id, "campaign_id")
    connection = _resolve_tiktok_connection(
        db, workspace_id, current_user.id, body.advertiser_id
    )
    fingerprint = mutation_fingerprint(
        {
            "platform": "tiktok",
            "action": "status_update",
            "object_type": "campaign",
            "object_id": safe_campaign_id,
            "account_id": connection.advertiser_id,
            "status": target_status,
            "reason": body.reason,
        }
    )
    replayed = await find_replayed_mutation_async(
        db, current_user.id, body.request_key, fingerprint
    )
    if replayed is not None:
        return replayed
    if not settings.tiktok_ads_enabled:
        delivery_problem(
            503,
            "PROVIDER_NOT_CONFIGURED",
            "TikTok Ads is not configured on this server",
        )

    try:
        token = await get_valid_access_token(db, connection, isolate_commit=True)
        current = await get_campaign_info(
            token, connection.advertiser_id, safe_campaign_id
        )
        previous_status = current.get("operation_status")
    except TikTokAdsNotConfigured as exc:
        capture_exception(exc, "tiktok_ads.mutate_status")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except TikTokAdsApiError as exc:
        capture_exception(exc, "tiktok_ads.mutate_status")
        delivery_problem(
            404 if "not found" in str(exc).lower() else 502,
            "TIKTOK_READ_FAILED",
            str(exc),
        )

    intent = begin_mutation_intent(
        db,
        platform="tiktok",
        owner_id=current_user.id,
        actor_id=current_user.id,
        account_id=connection.advertiser_id,
        object_type="campaign",
        object_id=safe_campaign_id,
        action="status_update",
        request_key=body.request_key,
        request_hash=fingerprint,
        reason=body.reason,
        previous_status=previous_status,
        new_status=target_status,
        workspace_id=workspace_id,
    )

    try:
        await update_tiktok_campaign_status(
            token, connection.advertiser_id, safe_campaign_id, target_status
        )
    except TikTokAdsNotConfigured as exc:
        abort_mutation_intent(db, intent)
        capture_exception(exc, "tiktok_ads.mutate_status")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except TikTokAdsApiError as exc:
        capture_exception(exc, "tiktok_ads.mutate_status")
        if getattr(exc, "uncertain", False):
            mark_mutation_uncertain(db, intent)
            delivery_problem(502, "TIKTOK_WRITE_UNKNOWN", str(exc))
        abort_mutation_intent(db, intent)
        delivery_problem(502, "TIKTOK_WRITE_FAILED", str(exc))

    now_ts = utcnow()
    normalized_status = "PAUSED" if target_status == "DISABLE" else "ACTIVE"
    response_payload = {
        "object_type": "campaign",
        "object_id": safe_campaign_id,
        "advertiser_id": connection.advertiser_id,
        "previous_status": previous_status,
        "status": normalized_status,
        "operation_status": target_status,
        "request_key": body.request_key,
        "replayed": False,
        "updated_at": now_ts.isoformat().replace("+00:00", "Z"),
    }
    confirm_mutation_intent(
        db,
        intent,
        response_payload=response_payload,
        new_status=target_status,
    )
    replayed_on_commit = commit_confirmed_mutation(
        db,
        intent,
        write_unknown_code="TIKTOK_WRITE_UNKNOWN",
        owner_id=current_user.id,
        request_key=body.request_key,
        fingerprint=fingerprint,
    )
    return replayed_on_commit if replayed_on_commit is not None else response_payload


@agent_router.post(
    "/campaigns/{campaign_id}/pause",
    response_model=TikTokCampaignStatusResponse,
    responses=TIKTOK_PARITY_ERROR_RESPONSES,
    description="Requires platform:write and campaigns:write. Idempotently pause (DISABLE) a TikTok Ads campaign and record a durable mutation audit row.",
)
async def pause_campaign(
    campaign_id: str,
    body: TikTokCampaignStatusRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    current_user: User = Depends(require_permission("campaigns:write")),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    return await _mutate_tiktok_status(
        campaign_id, "DISABLE", body, ctx.db, ws_id, current_user
    )


@agent_router.post(
    "/campaigns/{campaign_id}/enable",
    response_model=TikTokCampaignStatusResponse,
    responses=TIKTOK_PARITY_ERROR_RESPONSES,
    description="Requires platform:write and campaigns:write. Idempotently enable (ENABLE) a TikTok Ads campaign and record a durable mutation audit row.",
)
async def enable_campaign(
    campaign_id: str,
    body: TikTokCampaignStatusRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    current_user: User = Depends(require_permission("campaigns:write")),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    return await _mutate_tiktok_status(
        campaign_id, "ENABLE", body, ctx.db, ws_id, current_user
    )


@agent_router.patch(
    "/campaigns/{campaign_id}/budget",
    response_model=TikTokCampaignBudgetResponse,
    responses=TIKTOK_PARITY_ERROR_RESPONSES,
    description=(
        "Requires platform:write and campaigns:write. Idempotently update a TikTok Ads daily campaign budget "
        "in integer minor units with a 50% delta guardrail. Rejects non-daily budget modes."
    ),
)
async def update_campaign_budget(
    campaign_id: str,
    body: TikTokCampaignBudgetRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    current_user: User = Depends(require_permission("campaigns:write")),
):
    db = ctx.db
    ws_id = require_workspace_id(ctx.workspace_id)
    safe_campaign_id = validate_numeric_id(campaign_id, "campaign_id")
    connection = _resolve_tiktok_connection(db, ws_id, current_user.id, body.advertiser_id)
    fingerprint = mutation_fingerprint(
        {
            "platform": "tiktok",
            "action": "budget_update",
            "object_type": "campaign",
            "object_id": safe_campaign_id,
            "account_id": connection.advertiser_id,
            "daily_budget_minor": body.daily_budget_minor,
            "reason": body.reason,
            "confirm_large_delta": body.confirm_large_delta,
        }
    )
    replayed = await find_replayed_mutation_async(
        db, current_user.id, body.request_key, fingerprint
    )
    if replayed is not None:
        return replayed
    if not settings.tiktok_ads_enabled:
        delivery_problem(
            503,
            "PROVIDER_NOT_CONFIGURED",
            "TikTok Ads is not configured on this server",
        )

    await lock_mutation_object_async(
        db, "tiktok", connection.advertiser_id, "campaign", safe_campaign_id
    )

    try:
        token = await get_valid_access_token(db, connection, isolate_commit=True)
        current = await get_campaign_info(
            token, connection.advertiser_id, safe_campaign_id
        )
    except TikTokAdsNotConfigured as exc:
        capture_exception(exc, "tiktok_ads.update_campaign_budget")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except TikTokAdsApiError as exc:
        capture_exception(exc, "tiktok_ads.update_campaign_budget")
        delivery_problem(
            404 if "not found" in str(exc).lower() else 502,
            "TIKTOK_READ_FAILED",
            str(exc),
        )

    budget_mode = str(current.get("budget_mode") or "").strip().upper()
    if budget_mode != "BUDGET_MODE_DAY":
        delivery_problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            f"TikTok campaign budget_mode '{budget_mode or 'UNKNOWN'}' is not supported; only BUDGET_MODE_DAY campaigns may be updated",
        )
    previous_budget_minor = parse_strict_minor_int(
        current.get("daily_budget_minor"),
        label="daily_budget_minor",
        required=True,
        error_code="TIKTOK_READ_FAILED",
    )
    if previous_budget_minor == 0:
        delivery_problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            "TikTok campaign does not have a positive daily budget amount",
        )
    validate_budget_guardrails(
        new_budget_minor=body.daily_budget_minor,
        previous_budget_minor=previous_budget_minor,
        min_daily_budget_minor=None,
        confirm_large_delta=body.confirm_large_delta,
        max_daily_budget_minor=settings.MAX_DAILY_BUDGET_CENTS,
    )

    intent = begin_mutation_intent(
        db,
        platform="tiktok",
        owner_id=current_user.id,
        actor_id=current_user.id,
        account_id=connection.advertiser_id,
        object_type="campaign",
        object_id=safe_campaign_id,
        action="budget_update",
        request_key=body.request_key,
        request_hash=fingerprint,
        reason=body.reason,
        previous_budget_minor=previous_budget_minor,
        new_budget_minor=body.daily_budget_minor,
        workspace_id=ws_id,
    )

    minor_exponent = int(current.get("minor_exponent", 2))
    try:
        if minor_exponent == 2:
            await update_tiktok_campaign_budget(
                token,
                connection.advertiser_id,
                safe_campaign_id,
                body.daily_budget_minor,
            )
        else:
            await update_tiktok_campaign_budget(
                token,
                connection.advertiser_id,
                safe_campaign_id,
                body.daily_budget_minor,
                minor_exponent=minor_exponent,
            )
    except TikTokAdsNotConfigured as exc:
        abort_mutation_intent(db, intent)
        capture_exception(exc, "tiktok_ads.update_campaign_budget")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except TikTokAdsApiError as exc:
        capture_exception(exc, "tiktok_ads.update_campaign_budget")
        if getattr(exc, "uncertain", False):
            mark_mutation_uncertain(db, intent)
            delivery_problem(502, "TIKTOK_WRITE_UNKNOWN", str(exc))
        abort_mutation_intent(db, intent)
        delivery_problem(502, "TIKTOK_WRITE_FAILED", str(exc))

    now_ts = utcnow()
    response_payload = {
        "object_type": "campaign",
        "object_id": safe_campaign_id,
        "advertiser_id": connection.advertiser_id,
        "previous_budget_minor": previous_budget_minor,
        "daily_budget_minor": body.daily_budget_minor,
        "request_key": body.request_key,
        "replayed": False,
        "updated_at": now_ts.isoformat().replace("+00:00", "Z"),
    }
    confirm_mutation_intent(
        db,
        intent,
        response_payload=response_payload,
        new_budget_minor=body.daily_budget_minor,
    )
    replayed_on_commit = commit_confirmed_mutation(
        db,
        intent,
        write_unknown_code="TIKTOK_WRITE_UNKNOWN",
        owner_id=current_user.id,
        request_key=body.request_key,
        fingerprint=fingerprint,
    )
    return replayed_on_commit if replayed_on_commit is not None else response_payload


router.include_router(agent_router)
