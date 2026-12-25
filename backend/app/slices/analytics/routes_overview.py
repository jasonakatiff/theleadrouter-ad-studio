"""Cross-platform overview, workspace dashboard stats, and read-only bot routers."""

from datetime import date, timedelta, timezone
import sys
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from google.ads.googleads.errors import GoogleAdsException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_active_user, require_api_key_scope
from app.core.token_encryption import decrypt_token
from app.database import get_db
from app.services.facebook_service import (
    resolve_facebook_service,
    sanitize_meta_error,
    validate_meta_account_id,
)
from app.services.google_ads_service import (
    GoogleAdsConnectionError,
    GoogleAdsNotConfigured,
    get_campaign_performance,
    get_valid_access_token,
)
from app.services.tiktok_ads_service import (
    TikTokAdsApiError,
    TikTokAdsNotConfigured,
    get_campaign_performance as get_tiktok_campaign_performance,
    get_valid_access_token as get_valid_tiktok_access_token,
)
from app.slices.catalog import Brand, Product
from app.slices.connections import (
    GoogleAdsConnection,
    TikTokAdsConnection,
    tiktok_ads_module,
)
from app.slices.creative_studio import GeneratedAd, WinningAd
from app.slices.delivery import FacebookCampaign
from app.slices.platform import ApiKey, User
from app.slices.rls import clear_rls_context
from app.slices.workspace_deps import (
    WorkspaceContext,
    get_workspace_context,
    resolve_and_activate_workspace,
)
from app.slices.workspace_scope import with_workspace
from app.telemetry.runtime import capture_exception


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def _preset_date_range(preset: str) -> tuple[str, str]:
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
        last_prev = end.replace(day=1) - timedelta(days=1)
        start = last_prev.replace(day=1)
        end = last_prev
    else:
        start = end - timedelta(days=29)
    return start.isoformat(), end.isoformat()


def _normalize(
    platform: str,
    campaign_name: str,
    spend: float,
    impressions: int,
    clicks: int,
    conversions: float,
) -> Dict[str, Any]:
    resolved_conv = conversions or 0.0
    cpa = (spend / resolved_conv) if resolved_conv else None
    return {
        "platform": platform,
        "campaign_name": campaign_name,
        "spend": round(spend or 0.0, 2),
        "impressions": int(impressions or 0),
        "clicks": int(clicks or 0),
        "conversions": round(resolved_conv, 2),
        "cpa": round(cpa, 2) if cpa is not None else None,
    }


def _fetch_meta_rows(
    db: Session,
    user_id: str,
    ad_account_id: Optional[str],
    date_preset: str,
) -> List[Dict[str, Any]]:
    service = resolve_facebook_service(db, user_id)
    if service.ad_account_id is None and ad_account_id:
        service.ad_account_id = validate_meta_account_id(ad_account_id)
    if hasattr(service, "get_campaign_insights_summary"):
        insights_rows = service.get_campaign_insights_summary(
            service.ad_account_id, date_preset=date_preset
        )
        return [
            _normalize(
                "meta",
                row.get("campaign_name") or row.get("campaign_id") or "Unknown campaign",
                row.get("spend", 0.0),
                row.get("impressions", 0),
                row.get("clicks", 0),
                row.get("conversions", 0.0),
            )
            for row in insights_rows
        ]
    campaigns = service.get_campaigns(service.ad_account_id)
    rows = []
    for campaign in campaigns:
        insights = service.get_campaign_insights(
            campaign["id"], date_preset=date_preset
        )
        rows.append(
            _normalize(
                "meta",
                campaign.get("name") or campaign["id"],
                insights["spend"],
                insights["impressions"],
                insights["clicks"],
                insights["conversions"],
            )
        )
    return rows


async def _fetch_google_rows(
    db: Session, user_id: str, date_preset: str
) -> List[Dict[str, Any]]:
    active_ws = (
        db.info.get("_adstudio_rls_workspace_id") if hasattr(db, "info") else None
    ) or "default"
    connection = (
        with_workspace(
            db.query(GoogleAdsConnection), active_ws, GoogleAdsConnection
        )
        .filter(
            GoogleAdsConnection.user_id == user_id,
            GoogleAdsConnection.is_active.is_(True),
        )
        .first()
    )
    if connection is None:
        raise GoogleAdsConnectionError("No connected Google Ads account.")

    refresh_token = decrypt_token(connection.encrypted_refresh_token)
    await get_valid_access_token(db, connection)
    campaigns = await get_campaign_performance(
        refresh_token, connection.customer_id, date_preset=date_preset
    )
    return [
        _normalize(
            "google",
            campaign.get("name") or campaign["id"],
            campaign.get("cost", 0.0),
            campaign.get("impressions", 0),
            campaign.get("clicks", 0),
            campaign.get("conversions", 0.0),
        )
        for campaign in campaigns
    ]


async def _fetch_tiktok_rows(
    db: Session, user_id: str, date_preset: str
) -> List[Dict[str, Any]]:
    active_ws = (
        db.info.get("_adstudio_rls_workspace_id") if hasattr(db, "info") else None
    ) or "default"
    connection = (
        with_workspace(
            db.query(TikTokAdsConnection), active_ws, TikTokAdsConnection
        )
        .filter(
            TikTokAdsConnection.user_id == user_id,
            TikTokAdsConnection.is_active.is_(True),
        )
        .first()
    )
    if connection is None:
        raise TikTokAdsApiError("No connected TikTok Ads advertiser.")

    start, end = tiktok_ads_module._date_range(date_preset)
    token = await get_valid_tiktok_access_token(db, connection)
    campaigns = await get_tiktok_campaign_performance(
        token, connection.advertiser_id, start, end
    )
    return [
        _normalize(
            "tiktok",
            campaign.get("campaign_name")
            or str(campaign.get("campaign_id", "Unknown campaign")),
            float(campaign.get("spend", 0) or 0),
            int(campaign.get("impressions", 0) or 0),
            int(campaign.get("clicks", 0) or 0),
            float(campaign.get("conversion", 0) or 0),
        )
        for campaign in campaigns
    ]


async def build_overview(
    db: Session,
    user_id: str,
    date_preset: str = "last_30d",
    ad_account_id: Optional[str] = None,
) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    capture_fn = _shim("app.api.v1.overview", "capture_exception", capture_exception)
    meta_fn = _shim("app.api.v1.overview", "_fetch_meta_rows", _fetch_meta_rows)
    google_fn = _shim("app.api.v1.overview", "_fetch_google_rows", _fetch_google_rows)
    tiktok_fn = _shim("app.api.v1.overview", "_fetch_tiktok_rows", _fetch_tiktok_rows)

    try:
        rows.extend(
            await run_in_threadpool(
                meta_fn, db, user_id, ad_account_id, date_preset
            )
        )
    except Exception as exc:
        capture_fn(exc, "overview.build_overview")
        errors["meta"] = sanitize_meta_error(exc)

    try:
        rows.extend(await google_fn(db, user_id, date_preset))
    except GoogleAdsConnectionError as exc:
        capture_fn(exc, "overview.build_overview")
        errors["google"] = str(exc)
    except GoogleAdsNotConfigured as exc:
        capture_fn(exc, "overview.build_overview")
        errors["google"] = str(exc)
    except GoogleAdsException as exc:
        capture_fn(exc, "overview.build_overview")
        try:
            errors["google"] = "; ".join(e.message for e in exc.failure.errors)
        except Exception:
            errors["google"] = "Google Ads API error."
    except Exception as exc:
        capture_fn(exc, "overview.build_overview")
        errors["google"] = str(exc)

    try:
        rows.extend(await tiktok_fn(db, user_id, date_preset))
    except (TikTokAdsApiError, TikTokAdsNotConfigured) as exc:
        capture_fn(exc, "overview.build_overview")
        errors["tiktok"] = str(exc)
    except Exception as exc:
        capture_fn(exc, "overview.build_overview")
        errors["tiktok"] = str(exc)

    rows.sort(key=lambda row: row["spend"], reverse=True)
    return {"campaigns": rows, "errors": errors}


overview_router = APIRouter()


@overview_router.get("")
async def get_overview(
    ad_account_id: Optional[str] = None,
    date_preset: str = "last_30d",
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return await build_overview(
        ctx.db, getattr(ctx.user, "id"), date_preset, ad_account_id
    )


dashboard_router = APIRouter()


def _count_workspace_rows(db: Session, workspace_id: str, model_cls: Any) -> int:
    stmt = with_workspace(
        select(func.count()).select_from(model_cls),
        workspace_id,
        model_cls,
    )
    return int(db.scalar(stmt) or 0)


@dashboard_router.get("/stats")
def get_dashboard_stats(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = ctx.workspace_id
    recent_campaigns = ctx.db.scalars(
        with_workspace(
            select(FacebookCampaign)
            .order_by(FacebookCampaign.created_at.desc(), FacebookCampaign.id)
            .limit(10),
            ws_id,
            FacebookCampaign,
        )
    ).all()

    return {
        "brands_count": _count_workspace_rows(ctx.db, ws_id, Brand),
        "products_count": _count_workspace_rows(ctx.db, ws_id, Product),
        "generated_ads_count": _count_workspace_rows(ctx.db, ws_id, GeneratedAd),
        "templates_count": _count_workspace_rows(ctx.db, ws_id, WinningAd),
        "campaigns_count": _count_workspace_rows(ctx.db, ws_id, FacebookCampaign),
        "recent_activity": [
            {
                "id": campaign.id,
                "name": campaign.name,
                "type": "campaign",
                "status": campaign.status,
                "created_at": campaign.created_at.astimezone(timezone.utc).isoformat(),
            }
            for campaign in recent_campaigns
        ],
    }


bot_router = APIRouter()


@bot_router.get("/connections")
def list_connections(
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    api_key: ApiKey = Depends(require_api_key_scope("ads:read")),
    db: Session = Depends(get_db),
):
    if not api_key.created_by_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key is not bound to an owner and cannot read Ads Studio connections.",
        )
    owner = db.get(User, api_key.created_by_user_id)
    if owner is None or not owner.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key owner is inactive.",
        )
    ctx = resolve_and_activate_workspace(db, owner, x_workspace_id)
    try:
        google = (
            with_workspace(
                db.query(GoogleAdsConnection), ctx.workspace_id, GoogleAdsConnection
            )
            .filter(
                GoogleAdsConnection.user_id == api_key.created_by_user_id,
                GoogleAdsConnection.is_active.is_(True),
            )
            .all()
        )
        tiktok = (
            with_workspace(
                db.query(TikTokAdsConnection), ctx.workspace_id, TikTokAdsConnection
            )
            .filter(
                TikTokAdsConnection.user_id == api_key.created_by_user_id,
                TikTokAdsConnection.is_active.is_(True),
            )
            .all()
        )
        return {
            "google_ads": [
                {
                    "customer_id": connection.customer_id,
                    "account_name": connection.account_name,
                    "connected_at": connection.created_at,
                }
                for connection in google
            ],
            "tiktok_ads": [
                {
                    "advertiser_id": connection.advertiser_id,
                    "account_name": connection.account_name,
                    "connected_at": connection.created_at,
                }
                for connection in tiktok
            ],
            "capabilities": ["ads:read"],
            "writes_enabled": False,
        }
    finally:
        clear_rls_context(db)


@bot_router.get("/safety")
def safety_policy(_api_key: ApiKey = Depends(require_api_key_scope("ads:read"))):
    return {
        "can_read_performance": True,
        "can_draft_recommendations": False,
        "can_create_campaigns": False,
        "can_pause_campaigns": False,
        "can_enable_campaigns": False,
        "can_spend": False,
        "operator_action_required": "Use the Ads Studio dashboard for any write action after human review.",
    }


@bot_router.get("/overview")
async def read_overview(
    date_preset: str = "last_30d",
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    api_key: ApiKey = Depends(require_api_key_scope("ads:read")),
    db: Session = Depends(get_db),
):
    if not api_key.created_by_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key is not bound to an owner and cannot read Ads Studio performance.",
        )
    owner = db.get(User, api_key.created_by_user_id)
    if owner is None or not owner.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key owner is inactive.",
        )
    ctx = resolve_and_activate_workspace(db, owner, x_workspace_id)
    try:
        overview_fn = _shim("app.api.v1.bot", "build_overview", build_overview)
        return await overview_fn(ctx.db, api_key.created_by_user_id, date_preset)
    finally:
        clear_rls_context(db)
