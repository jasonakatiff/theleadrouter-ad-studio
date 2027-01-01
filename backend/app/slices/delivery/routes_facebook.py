"""Meta Ads OAuth, campaign management, and local persistence router for the delivery slice."""

from datetime import datetime, timedelta, timezone
import re
import sys
from typing import Annotated, Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from facebook_business.exceptions import FacebookRequestError
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_current_active_user, require_permission
from app.core.oauth_state import (
    create_oauth_state,
    get_oauth_state_cookie_name,
    set_oauth_state_cookie,
    verify_oauth_state_with_workspace,
)
from app.core.token_encryption import encrypt_token
from app.database import get_db
from app.delivery.budget import RequestDeferred, now_utc
from app.delivery.docs import DeliveryJobResult, LegacyDeliveryConflict
from app.delivery.mutations import (
    verify_meta_account_access,
    verify_meta_account_access_for_enqueue,
)
from app.delivery.schemas import AdRequest
from app.delivery.sync import revive_failed_syncs_for_user
from app.services.campaign_validation import currency_minor_unit_scale, money_to_minor
from app.services.facebook_service import (
    FacebookConnectionError,
    FacebookService,
    resolve_facebook_service,
    sanitize_meta_error,
)
from app.services.meta_ads_oauth import (
    MetaOAuthError,
    build_oauth_url,
    exchange_code,
    list_ad_accounts,
)
from app.services.meta_connection import personal_meta_connection, resolve_meta_connection
from app.slices.connections import MetaAdsConnection
from app.slices.platform import User
from app.slices.rls import clear_rls_context
from app.slices.workspace_deps import (
    WorkspaceContext,
    get_workspace_context,
    resolve_and_activate_workspace,
)
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception
from .models import FacebookAd, FacebookAdSet, FacebookCampaign, ManagedAd
from .routes_http import job_json, problem
from .routes_settings import campaign_settings_router
from .service import enqueue_delivery_job

PROVIDER = "meta-ads"


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def _settings():
    return _shim("app.api.v1.facebook", "settings", settings)


def _capture(exc: BaseException, location: str) -> None:
    fn = _shim("app.api.v1.facebook", "capture_exception", capture_exception)
    fn(exc, location)


def raise_if_budget_busy(error: BaseException) -> None:
    if isinstance(error, RequestDeferred):
        if error.may_have_written:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "WRITE_NEEDS_RECONCILIATION",
                        "message": "Facebook preparation stopped after a write; verify its result before retrying",
                        "details": None,
                    }
                },
            )
        raise HTTPException(
            status_code=429,
            detail={
                "error": {
                    "code": "REQUEST_BUDGET_BUSY",
                    "message": str(error),
                    "details": None,
                }
            },
            headers={
                "Retry-After": str(max(1, int((error.until - now_utc()).total_seconds()) + 1))
            },
        )


def _raise_if_meta_client_error(error: BaseException) -> None:
    if isinstance(error, FacebookRequestError):
        http_status = error.http_status()
        if isinstance(http_status, int) and 400 <= http_status < 500:
            raise HTTPException(status_code=400, detail=sanitize_meta_error(error))


def _raise_meta_error(
    error: Exception,
    context: str,
    *,
    status_code: int = 500,
    value_error_status: int = 422,
) -> None:
    if isinstance(error, HTTPException):
        raise error
    raise_if_budget_busy(error)
    _capture(error, context)
    if isinstance(error, ValueError):
        raise HTTPException(
            status_code=value_error_status,
            detail=sanitize_meta_error(error),
        ) from None
    raise HTTPException(
        status_code=status_code,
        detail=sanitize_meta_error(error),
    ) from None


def _enforce_meta_account(
    db: Session,
    current_user: User,
    service: FacebookService,
    ad_account_id: Optional[str],
) -> Optional[str]:
    if not ad_account_id:
        return None
    return verify_meta_account_access(db, current_user, ad_account_id, service)


facebook_router = APIRouter()
facebook_router.include_router(campaign_settings_router)


class SelectMetaAccountRequest(BaseModel):
    ad_account_id: str


def _require_meta_configured() -> None:
    cfg = _settings()
    if not cfg.facebook_ads_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Meta Ads OAuth is not configured on this server.",
        )


def get_facebook_service(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: Optional[WorkspaceContext] = Depends(get_workspace_context),
):
    has_ctx = isinstance(ctx, WorkspaceContext)
    resolved_db = ctx.db if has_ctx else db
    resolved_user = ctx.user if has_ctx else current_user
    try:
        return resolve_facebook_service(resolved_db, getattr(resolved_user, "id"))
    except FacebookConnectionError as exc:
        _capture(exc, "facebook.get_facebook_service")
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        _capture(exc, "facebook.get_facebook_service")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@facebook_router.get("/oauth/start")
async def start_meta_oauth(
    request: Request,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    _require_meta_configured()
    cfg = _settings()
    state_token = create_oauth_state(
        getattr(ctx.user, "id"), PROVIDER, workspace_id=ctx.workspace_id
    )
    set_oauth_state_cookie(response, state_token, secure=request.url.scheme == "https")
    return {
        "oauth_url": build_oauth_url(
            cfg.FACEBOOK_APP_ID, cfg.FACEBOOK_OAUTH_REDIRECT_URI, state_token
        )
    }


@facebook_router.get("/oauth/callback")
async def meta_oauth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    db: Session = Depends(get_db),
):
    if error:
        raise HTTPException(
            status_code=400, detail=error_description or f"Meta OAuth error: {error}"
        )
    if not code or not state:
        raise HTTPException(
            status_code=400, detail="Missing Meta OAuth authorization code or state"
        )
    state_cookie = request.cookies.get(get_oauth_state_cookie_name())
    if not state_cookie:
        raise HTTPException(status_code=400, detail="Missing OAuth state cookie")
    if state_cookie != state:
        raise HTTPException(
            status_code=400,
            detail="OAuth state mismatch between cookie and callback parameter",
        )
    cfg = _settings()
    try:
        user_id, state_ws_id = verify_oauth_state_with_workspace(state, PROVIDER)
        token_data = await exchange_code(
            code,
            cfg.FACEBOOK_APP_ID,
            cfg.FACEBOOK_APP_SECRET,
            cfg.FACEBOOK_OAUTH_REDIRECT_URI,
        )
        accounts = await list_ad_accounts(token_data["access_token"])
    except (ValueError, MetaOAuthError) as exc:
        _capture(exc, "facebook.meta_oauth_callback")
        raise HTTPException(status_code=400, detail=str(exc))
    if not accounts:
        raise HTTPException(
            status_code=400, detail="No Meta ad accounts are available for this login."
        )

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Resource not found.")
    cb_ctx = resolve_and_activate_workspace(db, user, x_workspace_id or state_ws_id)
    ws_id = require_workspace_id(cb_ctx.workspace_id)
    try:
        encrypted_token = encrypt_token(token_data["access_token"])
        expires_in = token_data.get("expires_in")
        expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            if isinstance(expires_in, (int, float))
            else None
        )
        granted_account_ids = {
            str(account.get("id") or "")
            for account in accounts
            if account.get("id")
        }
        select_required = len(granted_account_ids) > 1
        existing_rows = (
            with_workspace(
                db.query(MetaAdsConnection), ws_id, MetaAdsConnection
            )
            .filter(MetaAdsConnection.user_id == user_id)
            .all()
        )
        for row in existing_rows:
            if row.ad_account_id not in granted_account_ids:
                db.delete(row)
            else:
                row.is_active = False
        for account in accounts:
            account_id = str(account.get("id") or "")
            if not account_id:
                continue
            connection = (
                with_workspace(
                    db.query(MetaAdsConnection), ws_id, MetaAdsConnection
                )
                .filter(
                    MetaAdsConnection.user_id == user_id,
                    MetaAdsConnection.ad_account_id == account_id,
                )
                .first()
            )
            if not connection:
                connection = MetaAdsConnection(
                    workspace_id=ws_id,
                    user_id=user_id,
                    ad_account_id=account_id,
                    encrypted_access_token=encrypted_token,
                )
                db.add(connection)
            connection.account_name = account.get("name")
            connection.encrypted_access_token = encrypted_token
            connection.access_token_expires_at = expires_at
            connection.is_active = not select_required
        revive_failed_syncs_for_user(db, user_id, list(granted_account_ids))
        db.commit()
    finally:
        clear_rls_context(db)

    query_suffix = "select=1" if select_required else "connected=1"
    return RedirectResponse(
        url=f"{cfg.FRONTEND_URL.rstrip('/')}/facebook-campaigns?{query_suffix}"
    )


@facebook_router.get("/connection")
def meta_connection_status(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    public, _token = resolve_meta_connection(
        ctx.db, getattr(ctx.user, "id"), workspace_id=ctx.workspace_id
    )
    return {**public, "oauth_available": _settings().facebook_ads_enabled}


@facebook_router.get("/connections")
def meta_connections(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    connections = (
        with_workspace(ctx.db.query(MetaAdsConnection), ws_id, MetaAdsConnection)
        .filter(MetaAdsConnection.user_id == getattr(ctx.user, "id"))
        .order_by(MetaAdsConnection.ad_account_id)
        .all()
    )
    return {
        "connections": [
            {
                "ad_account_id": connection.ad_account_id,
                "account_name": connection.account_name,
                "selected": connection.is_active,
            }
            for connection in connections
        ]
    }


@facebook_router.post("/connection/select")
def select_meta_connection(
    body: SelectMetaAccountRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    account_id = (
        body.ad_account_id
        if body.ad_account_id.startswith("act_")
        else f"act_{body.ad_account_id}"
    )
    connection = (
        with_workspace(ctx.db.query(MetaAdsConnection), ws_id, MetaAdsConnection)
        .filter(
            MetaAdsConnection.user_id == user_id,
            MetaAdsConnection.ad_account_id == account_id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(
            status_code=404, detail="Meta ad account is not available for this user."
        )
    public, _token = personal_meta_connection(connection)
    if not public["connected"]:
        raise HTTPException(
            status_code=409 if public["state"] == "expired" else 503,
            detail=public["error"]["message"],
        )
    with_workspace(ctx.db.query(MetaAdsConnection), ws_id, MetaAdsConnection).filter(
        MetaAdsConnection.user_id == user_id
    ).update({MetaAdsConnection.is_active: False}, synchronize_session="fetch")
    connection.is_active = True
    revive_failed_syncs_for_user(ctx.db, user_id, [account_id])
    ctx.db.commit()
    return meta_connection_status(ctx)


@facebook_router.delete("/connection")
def disconnect_meta_connection(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    with_workspace(ctx.db.query(MetaAdsConnection), ws_id, MetaAdsConnection).filter(
        MetaAdsConnection.user_id == getattr(ctx.user, "id")
    ).delete(synchronize_session="fetch")
    ctx.db.commit()
    return {"message": "Disconnected"}


@facebook_router.get("/accounts")
def get_ad_accounts(
    refresh: bool = False,
    service: FacebookService = Depends(get_facebook_service),
    _current_user: User = Depends(get_current_active_user),
):
    try:
        return service.get_ad_accounts(force_refresh=refresh)
    except Exception as exc:
        _raise_meta_error(exc, "facebook.get_ad_accounts")


@facebook_router.get("/campaigns")
def read_campaigns(
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        campaigns = service.get_campaigns(checked_account)
        return [dict(c) for c in campaigns]
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_campaigns")


@facebook_router.post("/campaigns")
def create_campaign(
    campaign: Dict[str, Any],
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(require_permission("campaigns:write")),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        result = service.create_campaign(campaign, checked_account)
        return dict(result)
    except Exception as exc:
        _raise_if_meta_client_error(exc)
        _raise_meta_error(exc, "facebook.create_campaign", value_error_status=400)


@facebook_router.get("/pixels")
def read_pixels(
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        pixels = service.get_pixels(checked_account)
        return [dict(p) for p in pixels]
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_pixels")


@facebook_router.get("/pages")
def read_pages(
    ad_account_id: Optional[str] = None,
    refresh: bool = False,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        return service.get_pages(checked_account, force_refresh=refresh)
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_pages")


@facebook_router.get("/adsets")
def read_adsets(
    ad_account_id: Optional[str] = None,
    campaign_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        adsets = service.get_adsets(checked_account, campaign_id)
        return [dict(a) for a in adsets]
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_adsets")


@facebook_router.post("/adsets")
def create_adset(
    adset: Dict[str, Any],
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(require_permission("campaigns:write")),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        result = service.create_adset(adset, checked_account)
        return dict(result)
    except Exception as exc:
        _raise_if_meta_client_error(exc)
        _raise_meta_error(exc, "facebook.create_adset", value_error_status=400)


@facebook_router.post("/creatives")
def create_creative(
    creative: Dict[str, Any],
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(require_permission("campaigns:write")),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        result = service.create_creative(creative, checked_account)
        return dict(result)
    except Exception as exc:
        _raise_meta_error(exc, "facebook.create_creative", value_error_status=400)


@facebook_router.post(
    "/ads",
    status_code=202,
    responses={202: {"model": DeliveryJobResult}, 409: {"model": LegacyDeliveryConflict}},
    description="Requires campaigns:write. Queue final ad creation using an existing Meta "
    "ad set and creative. Requires ad_account_id and an Idempotency-Key unique per buyer "
    "across delivery submissions. Reuse the same key and payload after a lost response. "
    "Returns a job, not a Meta ad ID; poll GET /api/v1/delivery/jobs/{id}. "
    "PAUSED is the default; ACTIVE is allowed. Legacy errors retain their detail wrapper.",
)
def create_ad(
    ad: AdRequest,
    ad_account_id: str = Query(Ellipsis, pattern=r"^(act_)?[0-9]+$"),
    idempotency_key: str = Header(Ellipsis, alias="Idempotency-Key", min_length=1, max_length=160),
    current_user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    account_id = verify_meta_account_access_for_enqueue(ctx.db, current_user, ad_account_id)
    try:
        job = enqueue_delivery_job(
            ctx.db,
            ctx.workspace_id,
            current_user.id,
            idempotency_key,
            account_id,
            "ad",
            {**ad.model_dump(), "reused_creative": True},
        )
        return job_json(job)
    except ValueError as error:
        ctx.db.rollback()
        problem(409, "SUBMISSION_CONFLICT", str(error))


@facebook_router.get("/ads")
def read_ads(
    adset_id: str,
    service: FacebookService = Depends(get_facebook_service),
    _current_user: User = Depends(get_current_active_user),
):
    try:
        ads = service.get_ads(adset_id)
        return [dict(a) for a in ads]
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_ads")


@facebook_router.get("/insights")
def read_insights(
    ad_account_id: Optional[str] = None,
    level: str = "campaign",
    date_preset: str = "last_30d",
    since: Optional[str] = None,
    until: Optional[str] = None,
    breakdown: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        time_range = {"since": since, "until": until} if since and until else None
        return service.get_insights(
            ad_account_id=checked_account,
            level=level,
            date_preset=date_preset,
            time_range=time_range,
            breakdown=breakdown,
        )
    except Exception as exc:
        _raise_meta_error(exc, "facebook.read_insights")


@facebook_router.post("/campaigns/save")
def save_campaign_locally(
    campaign_data: Dict[str, Any],
    current_user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    try:
        import uuid
        camp_id = campaign_data.get("id") or str(uuid.uuid4())
        existing = (
            db.scalar(
                with_workspace(
                    select(FacebookCampaign).where(FacebookCampaign.id == camp_id),
                    ctx.workspace_id,
                    FacebookCampaign,
                )
            )
            if camp_id
            else None
        )
        if existing:
            if existing.created_by_id and existing.created_by_id != current_user.id and not current_user.has_role("admin"):
                raise HTTPException(status_code=403, detail="Campaign belongs to another buyer")
            return {"message": "Campaign already exists", "id": existing.id}

        currency = campaign_data.get("currency")
        scale = currency_minor_unit_scale(currency)
        raw_budget = campaign_data.get("dailyBudget")
        daily_budget_minor = money_to_minor(raw_budget, currency=currency) if raw_budget not in (None, "") else None
        daily_budget = daily_budget_minor // scale if daily_budget_minor is not None else None

        new_campaign = FacebookCampaign(
            workspace_id=require_workspace_id(ctx.workspace_id),
            created_by_id=current_user.id,
            id=camp_id,
            name=campaign_data.get("name"),
            objective=campaign_data.get("objective"),
            budget_type=campaign_data.get("budgetType", "ABO"),
            daily_budget=daily_budget,
            daily_budget_minor=daily_budget_minor,
            bid_strategy=campaign_data.get("bidStrategy"),
            status=campaign_data.get("status"),
            fb_campaign_id=campaign_data.get("fbCampaignId"),
        )
        db.add(new_campaign)
        db.commit()
        db.refresh(new_campaign)
        return {"message": "Campaign saved locally", "id": new_campaign.id}
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        raise_if_budget_busy(exc)
        _capture(exc, "facebook.save_campaign_locally")
        db.rollback()
        raise HTTPException(status_code=500, detail="Error saving campaign locally")


@facebook_router.post("/adsets/save")
def save_adset_locally(
    adset_data: Dict[str, Any],
    current_user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    try:
        import uuid
        adset_id = adset_data.get("id") or str(uuid.uuid4())
        existing = (
            db.scalar(
                with_workspace(
                    select(FacebookAdSet).where(FacebookAdSet.id == adset_id),
                    ctx.workspace_id,
                    FacebookAdSet,
                )
            )
            if adset_id
            else None
        )
        if existing:
            if existing.created_by_id and existing.created_by_id != current_user.id and not current_user.has_role("admin"):
                raise HTTPException(status_code=403, detail="AdSet belongs to another buyer")
            if adset_data.get("isExisting"):
                existing.targeting = None
                db.commit()
            elif isinstance(adset_data.get("targeting"), dict):
                existing.targeting = adset_data["targeting"]
                db.commit()
            return {"message": "AdSet already exists", "id": existing.id}

        campaign_id = adset_data.get("campaignId")
        if not campaign_id:
            raise HTTPException(status_code=400, detail="campaignId is required")

        parent_campaign = db.scalar(
            with_workspace(
                select(FacebookCampaign).where(FacebookCampaign.id == campaign_id),
                ctx.workspace_id,
                FacebookCampaign,
            )
        )
        if (
            parent_campaign
            and parent_campaign.created_by_id
            and parent_campaign.created_by_id != current_user.id
            and not current_user.has_role("admin")
        ):
            raise HTTPException(status_code=403, detail="Parent campaign belongs to another buyer")

        currency = adset_data.get("currency")
        scale = currency_minor_unit_scale(currency)
        raw_budget = adset_data.get("dailyBudget")
        daily_budget_minor = money_to_minor(raw_budget, currency=currency) if raw_budget not in (None, "") else None
        daily_budget = daily_budget_minor // scale if daily_budget_minor is not None else None

        raw_bid = adset_data.get("bidAmount")
        bid_amount_minor = money_to_minor(raw_bid, currency=currency) if raw_bid not in (None, "") else None
        bid_amount = bid_amount_minor // scale if bid_amount_minor is not None else None

        new_adset = FacebookAdSet(
            workspace_id=require_workspace_id(ctx.workspace_id),
            created_by_id=current_user.id,
            id=adset_id,
            campaign_id=campaign_id,
            name=adset_data.get("name"),
            optimization_goal=adset_data.get("optimizationGoal"),
            daily_budget=daily_budget,
            daily_budget_minor=daily_budget_minor,
            bid_strategy=adset_data.get("bidStrategy"),
            bid_amount=bid_amount,
            bid_amount_minor=bid_amount_minor,
            targeting=None if adset_data.get("isExisting") else adset_data.get("targeting"),
            pixel_id=adset_data.get("pixelId"),
            conversion_event=adset_data.get("conversionEvent"),
            status=adset_data.get("status"),
            fb_adset_id=adset_data.get("fbAdsetId"),
        )
        db.add(new_adset)
        db.commit()
        db.refresh(new_adset)
        return {"message": "AdSet saved locally", "id": new_adset.id}
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        raise_if_budget_busy(exc)
        _capture(exc, "facebook.save_adset_locally")
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))


@facebook_router.post("/ads/save")
def save_ad_locally(
    ad_data: Dict[str, Any],
    current_user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    try:
        fb_ad_id = ad_data.get("fbAdId")
        local_id = ad_data.get("id")
        identity = fb_ad_id or local_id
        if not identity:
            raise HTTPException(status_code=422, detail="An ad identity is required")
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 195558004))"),
            {"identity": identity},
        )
        managed = (
            db.scalar(
                with_workspace(
                    select(ManagedAd).where(ManagedAd.fb_ad_id == fb_ad_id),
                    ctx.workspace_id,
                    ManagedAd,
                )
            )
            if fb_ad_id
            else None
        )
        if (
            managed
            and managed.owner_id != current_user.id
            and not current_user.has_role("admin")
        ):
            raise HTTPException(status_code=403, detail="Ad belongs to another buyer")
        if fb_ad_id:
            existing = db.scalar(
                with_workspace(
                    select(FacebookAd).where(FacebookAd.fb_ad_id == fb_ad_id),
                    ctx.workspace_id,
                    FacebookAd,
                )
            )
        elif local_id:
            existing = db.scalar(
                with_workspace(
                    select(FacebookAd).where(FacebookAd.id == local_id),
                    ctx.workspace_id,
                    FacebookAd,
                )
            )
        else:
            existing = None
        if existing:
            if existing.created_by_id and existing.created_by_id != current_user.id and not current_user.has_role("admin"):
                raise HTTPException(status_code=403, detail="Ad belongs to another buyer")
            return {"message": "Ad already saved locally", "id": existing.id}

        adset_id = ad_data.get("adsetId")
        if adset_id:
            parent_adset = db.scalar(
                with_workspace(
                    select(FacebookAdSet).where(FacebookAdSet.id == adset_id),
                    ctx.workspace_id,
                    FacebookAdSet,
                )
            )
            if (
                parent_adset
                and parent_adset.created_by_id
                and parent_adset.created_by_id != current_user.id
                and not current_user.has_role("admin")
            ):
                raise HTTPException(status_code=403, detail="Parent adset belongs to another buyer")

        import uuid
        new_ad = FacebookAd(
            workspace_id=require_workspace_id(ctx.workspace_id),
            created_by_id=current_user.id,
            id=local_id or str(uuid.uuid4()),
            adset_id=ad_data.get("adsetId"),
            name=ad_data.get("name"),
            creative_name=ad_data.get("creativeName"),
            image_url=ad_data.get("imageUrl"),
            media_type=ad_data.get("mediaType", "image"),
            video_url=ad_data.get("videoUrl"),
            video_id=ad_data.get("videoId"),
            thumbnail_url=ad_data.get("thumbnailUrl"),
            bodies=ad_data.get("bodies"),
            headlines=ad_data.get("headlines"),
            description=ad_data.get("description"),
            cta=ad_data.get("cta"),
            website_url=ad_data.get("websiteUrl"),
            status=ad_data.get("status"),
            fb_ad_id=fb_ad_id,
            fb_creative_id=ad_data.get("fbCreativeId"),
        )
        db.add(new_ad)
        db.flush()
        if managed:
            managed.local_ad_id = new_ad.id
        db.commit()
        db.refresh(new_ad)
        return {"message": "Ad saved locally", "id": new_ad.id}
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        raise_if_budget_busy(exc)
        _capture(exc, "facebook.save_ad_locally")
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))


@facebook_router.post("/upload-image")
def upload_image(
    data: Dict[str, str],
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(require_permission("campaigns:write")),
    db: Session = Depends(get_db),
):
    try:
        image_url = data.get("image_url")
        if not image_url:
            raise HTTPException(status_code=400, detail="image_url is required")
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        image_hash = service.upload_image(image_url, checked_account)
        return {"image_hash": image_hash}
    except HTTPException:
        raise
    except Exception as exc:
        _raise_meta_error(exc, "facebook.upload_image")


@facebook_router.post("/upload-video")
def upload_video(
    data: Dict[str, Any],
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(require_permission("campaigns:write")),
    db: Session = Depends(get_db),
):
    video_url = data.get("video_url")
    if not video_url:
        raise HTTPException(status_code=400, detail="video_url is required")

    raw_timeout = data.get("timeout", 600)
    if (
        isinstance(raw_timeout, bool)
        or not isinstance(raw_timeout, (int, float))
        or raw_timeout < 1
        or raw_timeout > 600
    ):
        raise HTTPException(
            status_code=422,
            detail="timeout must be a number between 1 and 600 seconds",
        )
    timeout = int(raw_timeout)

    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        wait_for_ready = bool(data.get("wait_for_ready", True))
        return service.upload_video(
            video_url,
            checked_account,
            wait_for_ready=wait_for_ready,
            timeout=timeout,
        )
    except HTTPException:
        raise
    except Exception as exc:
        _raise_meta_error(exc, "facebook.upload_video")


@facebook_router.get("/video-status/{video_id}")
def get_video_status(
    video_id: str,
    service: FacebookService = Depends(get_facebook_service),
    _current_user: User = Depends(get_current_active_user),
):
    try:
        return service.get_video_status(video_id)
    except Exception as exc:
        _raise_meta_error(exc, "facebook.get_video_status")


@facebook_router.get("/video-thumbnails/{video_id}")
def get_video_thumbnails(
    video_id: str,
    service: FacebookService = Depends(get_facebook_service),
    _current_user: User = Depends(get_current_active_user),
):
    try:
        thumbnails = service.get_video_thumbnails(video_id)
        return {"thumbnails": thumbnails}
    except Exception as exc:
        _raise_meta_error(exc, "facebook.get_video_thumbnails")


@facebook_router.get("/locations/search")
def search_locations(
    q: str,
    type: str = "city",
    limit: int = 10,
    ad_account_id: Optional[str] = None,
    service: FacebookService = Depends(get_facebook_service),
    _current_user: User = Depends(get_current_active_user),
):
    try:
        locations = service.search_locations(q, type, limit, ad_account_id)
        return [dict(loc) for loc in locations]
    except Exception as exc:
        _raise_meta_error(exc, "facebook.search_locations")


@facebook_router.get("/custom-audiences")
def read_custom_audiences(
    ad_account_id: str,
    refresh: bool = False,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        return service.get_custom_audiences(checked_account, force_refresh=refresh)
    except Exception as error:
        _raise_meta_error(error, "facebook.read_custom_audiences", status_code=502)


@facebook_router.get("/instagram-accounts")
def read_instagram_accounts(
    ad_account_id: str,
    page_id: Optional[str] = None,
    refresh: bool = False,
    service: FacebookService = Depends(get_facebook_service),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    if page_id is not None and not re.fullmatch(r"[0-9]+", page_id):
        raise HTTPException(status_code=422, detail="Facebook page ID must contain only digits")
    try:
        checked_account = _enforce_meta_account(db, current_user, service, ad_account_id)
        return service.get_instagram_accounts(
            checked_account,
            page_id=page_id,
            force_refresh=refresh,
        )
    except Exception as error:
        _raise_meta_error(error, "facebook.read_instagram_accounts", status_code=502)
