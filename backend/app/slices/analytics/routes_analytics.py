"""Workspace-scoped analytics sources, accounts, creative linking, and pattern reporting router."""

from datetime import timedelta
import sys
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, select

from app.analytics import config
from app.analytics.patterns import analyze_patterns
from app.analytics.schemas import (
    CreativeLink,
    PatternConfig,
    PatternMetric,
    SourceConfig,
    SourceCreate,
    SourceEdit,
)
from app.analytics.sync import authorized, options
from app.core.config import settings
from app.core.deps import require_permission, require_role
from app.slices.catalog import Brand, Product
from app.slices.connections import GoogleAdsConnection, TikTokAdsConnection
from app.slices.creative_studio import (
    CreativeAsset,
    WinningAd,
    lock_asset,
    record_creative_event,
    snapshot_creative_asset,
)
from app.slices.delivery import DeliveryRoute, ManagedAd, page, problem
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from .models import (
    AnalyticsAccount,
    AnalyticsAd,
    AnalyticsSettings,
    AnalyticsSource,
    AnalyticsStagedRow,
)
from .service import (
    analytics_now,
    collect_workspace_observations,
    record_analytics_audit,
)


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def _now():
    return _shim("app.analytics.api", "now", analytics_now)()


def _cfg():
    return _shim("app.analytics.api", "settings", settings)


def scope(user: Any, all_users: bool) -> None:
    if all_users and not user.has_role("admin"):
        problem(403, "ADMIN_REQUIRED", "Only admins can report across users")


def source_owned(db, workspace_id: str, user: Any, identity: str) -> AnalyticsSource:
    source = db.scalar(
        with_workspace(
            select(AnalyticsSource).where(AnalyticsSource.id == identity),
            workspace_id,
            AnalyticsSource,
        )
    )
    if not source or source.owner_id != user.id:
        problem(404, "NOT_FOUND", "Import source not found")
    return source


def account_owned(
    db, workspace_id: str, user: Any, identity: str
) -> tuple[AnalyticsAccount, AnalyticsSource]:
    account = db.scalar(
        with_workspace(
            select(AnalyticsAccount).where(AnalyticsAccount.id == identity),
            workspace_id,
            AnalyticsAccount,
        )
    )
    if not account:
        problem(404, "NOT_FOUND", "Reporting account not found")
    return account, source_owned(db, workspace_id, user, account.source_id)


def configured(platform: str) -> bool:
    cfg = _cfg()
    return (
        cfg.google_ads_enabled
        if platform == "google"
        else cfg.tiktok_ads_enabled
    )


def pattern_options(db) -> PatternConfig:
    row = db.get(AnalyticsSettings, "patterns")
    return PatternConfig.model_validate(row.values if row else {})


def _save_setting(db, workspace_id: str, user: Any, key: str, values: dict[str, Any]) -> None:
    row = db.get(AnalyticsSettings, key)
    before = row.values if row else None
    if row is None:
        row = AnalyticsSettings(key=key, values=values)
        db.add(row)
    row.values = values
    row.updated_by_id = user.id
    row.updated_at = _now()
    record_analytics_audit(
        db,
        workspace_id,
        user.id,
        key,
        "settings_updated",
        {"before": before, "after": values},
    )


analytics_router = APIRouter(route_class=DeliveryRoute)


@analytics_router.get("/settings")
def get_settings(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return {
        "providers": {p: options(ctx.db, p).model_dump() for p in config.PLATFORMS},
        "patterns": pattern_options(ctx.db).model_dump(),
        "configured": {p: configured(p) for p in config.PLATFORMS},
        "can_edit": ctx.user.has_role("admin"),
    }


@analytics_router.put("/settings/patterns")
def save_patterns(
    data: PatternConfig,
    user: User = Depends(require_role("admin")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    _save_setting(ctx.db, ctx.workspace_id, user, "patterns", data.model_dump())
    ctx.db.commit()
    return {"config": data.model_dump()}


@analytics_router.put("/settings/{platform}")
def save_provider(
    platform: Literal["google", "tiktok"],
    data: SourceConfig,
    user: User = Depends(require_role("admin")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    _save_setting(ctx.db, ctx.workspace_id, user, platform, data.model_dump())
    now_val = _now()
    idle_accounts = ctx.db.scalars(
        with_workspace(
            select(AnalyticsAccount)
            .join(AnalyticsSource)
            .where(
                AnalyticsSource.platform == platform,
                AnalyticsAccount.status == "idle",
            ),
            ctx.workspace_id,
            AnalyticsAccount,
            AnalyticsSource,
        )
    )
    for account in idle_accounts:
        account.next_run_at = (
            max(
                now_val,
                account.last_success_at
                + timedelta(seconds=data.performance_interval_seconds),
            )
            if account.last_success_at
            else now_val
        )
        if account.last_reconciled_at:
            account.next_run_at = min(
                account.next_run_at,
                max(
                    now_val,
                    account.last_reconciled_at
                    + timedelta(hours=data.reconcile_interval_hours),
                ),
            )
    ctx.db.commit()
    return {"config": data.model_dump()}


@analytics_router.get("/connections")
def connections(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    rows = []
    for platform, model_cls, field in (
        ("google", GoogleAdsConnection, "customer_id"),
        ("tiktok", TikTokAdsConnection, "advertiser_id"),
    ):
        stmt = with_workspace(
            select(model_cls).where(
                model_cls.user_id == ctx.user.id,
                model_cls.is_active.is_(True),
            ),
            ctx.workspace_id,
            model_cls,
        )
        for conn in ctx.db.scalars(stmt):
            rows.append(
                {
                    "id": conn.id,
                    "platform": platform,
                    "name": conn.account_name or getattr(conn, field),
                    "account_id": getattr(conn, field),
                    "configured": configured(platform),
                }
            )
    return page(rows, len(rows), len(rows), 0)


@analytics_router.get("/sources")
def sources(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    q = with_workspace(
        select(AnalyticsSource).where(AnalyticsSource.owner_id == ctx.user.id),
        ctx.workspace_id,
        AnalyticsSource,
    )
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    return page(
        [
            {
                "id": s.id,
                "platform": s.platform,
                "owner_id": s.owner_id,
                "enabled": s.enabled,
                "connection_active": authorized(ctx.db, s),
                "configured": configured(s.platform),
                "discovered_at": s.discovered_at,
                "next_discovery_at": s.next_discovery_at,
                "error_message": s.error_message,
                "discovering": s.discovery_state is not None,
            }
            for s in ctx.db.scalars(
                q.order_by(AnalyticsSource.created_at, AnalyticsSource.id)
                .limit(limit)
                .offset(offset)
            )
        ],
        total,
        limit,
        offset,
    )


@analytics_router.post("/sources", status_code=201)
def create_source(
    data: SourceCreate,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    model_cls = (
        GoogleAdsConnection if data.platform == "google" else TikTokAdsConnection
    )
    conn = ctx.db.scalar(
        with_workspace(
            select(model_cls).where(model_cls.id == data.connection_id),
            ws_id,
            model_cls,
        )
    )
    if not conn or conn.user_id != user.id or not conn.is_active:
        problem(
            404, "CONNECTION_REQUIRED", "Select an active connection owned by your user"
        )
    if not configured(data.platform):
        problem(
            503,
            "PROVIDER_CONFIGURATION",
            "Configure this platform before enabling imports",
        )
    key = (
        "google_connection_id"
        if data.platform == "google"
        else "tiktok_connection_id"
    )
    lock_asset(ctx.db, "analytics-source:" + data.platform + ":" + conn.id)
    source = ctx.db.scalar(
        with_workspace(
            select(AnalyticsSource).where(getattr(AnalyticsSource, key) == conn.id),
            ws_id,
            AnalyticsSource,
        )
    )
    if source is None:
        source = AnalyticsSource(
            workspace_id=ws_id,
            platform=data.platform,
            owner_id=user.id,
            **{key: conn.id},
        )
        ctx.db.add(source)
        ctx.db.flush()
    source.enabled = True
    record_analytics_audit(
        ctx.db, ws_id, user.id, source.id, "source_enabled", {"platform": data.platform}
    )
    ctx.db.commit()
    return {"id": source.id, "enabled": True}


@analytics_router.patch("/sources/{source_id}")
def edit_source(
    source_id: str,
    data: SourceEdit,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    source = source_owned(ctx.db, ws_id, user, source_id)
    source.enabled = data.enabled
    record_analytics_audit(
        ctx.db,
        ws_id,
        user.id,
        source.id,
        "source_enabled" if data.enabled else "source_paused",
        {},
    )
    ctx.db.commit()
    return {"id": source.id, "enabled": source.enabled}


@analytics_router.post("/sources/{source_id}/discover")
def refresh_discovery(
    source_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    source = source_owned(ctx.db, ws_id, user, source_id)
    if not source.enabled or not authorized(ctx.db, source):
        problem(409, "SOURCE_INACTIVE", "Enable an active connected source first")
    now_val = _now()
    if (
        source.next_discovery_at <= now_val
        and source.failures <= options(ctx.db, source.platform).max_read_retries
    ) or (
        not source.error_message
        and (
            source.discovery_state
            or source.discovered_at
            and source.discovered_at
            > now_val - timedelta(seconds=config.MANUAL_COOLDOWN_SECONDS)
        )
    ):
        return {"id": source.id, "coalesced": True}
    source.next_discovery_at = now_val
    source.failures = 0
    source.discovery_state = None
    source.error_message = None
    record_analytics_audit(
        ctx.db, ws_id, user.id, source.id, "discovery_requested", {}
    )
    ctx.db.commit()
    return {"id": source.id, "coalesced": False}


@analytics_router.get("/accounts")
def accounts(
    platform: Optional[Literal["google", "tiktok"]] = None,
    all_users: bool = False,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    scope(ctx.user, all_users)
    q = with_workspace(
        select(AnalyticsAccount, AnalyticsSource).join(AnalyticsSource),
        ctx.workspace_id,
        AnalyticsAccount,
        AnalyticsSource,
    )
    if not all_users:
        q = q.where(AnalyticsSource.owner_id == ctx.user.id)
    if platform:
        q = q.where(AnalyticsSource.platform == platform)
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    result = []
    for a, s in ctx.db.execute(
        q.order_by(AnalyticsAccount.name, AnalyticsAccount.id)
        .limit(limit)
        .offset(offset)
    ):
        result.append(
            {
                **{
                    k: getattr(a, k)
                    for k in (
                        "id",
                        "external_id",
                        "name",
                        "currency",
                        "timezone",
                        "status",
                        "enabled",
                        "last_success_at",
                        "last_reconciled_at",
                        "next_run_at",
                        "failures",
                        "error_message",
                    )
                },
                "platform": s.platform,
                "source_id": s.id,
                "owner_id": s.owner_id,
                "source_enabled": s.enabled,
                "can_manage": s.owner_id == ctx.user.id
                and ctx.user.has_permission("campaigns:write"),
            }
        )
    return page(result, total, limit, offset)


@analytics_router.post("/accounts/{account_id}/sync")
def request_sync(
    account_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    account, source = account_owned(ctx.db, ws_id, user, account_id)
    if not source.enabled or not authorized(ctx.db, source) or not account.enabled:
        problem(409, "SOURCE_INACTIVE", "Enable an active connected source first")
    now_val = _now()
    if account.status in {"waiting", "deferred", "retry_wait"} or (
        account.status != "failed"
        and (
            account.next_run_at <= now_val
            or account.last_success_at
            and account.last_success_at
            > now_val - timedelta(seconds=config.MANUAL_COOLDOWN_SECONDS)
        )
    ):
        return {"id": account.id, "coalesced": True}
    if account.status == "failed":
        account.report_state = None
        ctx.db.execute(
            with_workspace(
                delete(AnalyticsStagedRow).where(
                    AnalyticsStagedRow.account_id == account.id
                ),
                ws_id,
                AnalyticsStagedRow,
            )
        )
    account.status = "idle"
    account.next_run_at = now_val
    account.failures = 0
    account.error_message = None
    account.requested_by_id = user.id
    record_analytics_audit(ctx.db, ws_id, user.id, account.id, "sync_requested", {})
    ctx.db.commit()
    return {"id": account.id, "coalesced": False}


def _ad_json(db, ad: AnalyticsAd, account: AnalyticsAccount, source: AnalyticsSource, user: Any):
    linker = db.get(User, ad.linked_by_id) if ad.linked_by_id else None
    return {
        **{
            k: getattr(ad, k)
            for k in (
                "id",
                "external_id",
                "name",
                "dimensions",
                "creative_asset_id",
                "creative_snapshot",
                "binding_revision",
                "linked_at",
                "linked_by_id",
                "imported_at",
            )
        },
        "linked_by_name": linker.name if linker else None,
        "platform": source.platform,
        "account_id": account.external_id,
        "account_name": account.name,
        "can_edit": source.owner_id == user.id
        and user.has_permission("campaigns:write"),
    }


@analytics_router.get("/ads")
def ads(
    platform: Optional[Literal["google", "tiktok"]] = None,
    account_id: Optional[str] = None,
    unlinked: bool = False,
    all_users: bool = False,
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    scope(ctx.user, all_users)
    q = with_workspace(
        select(AnalyticsAd, AnalyticsAccount, AnalyticsSource)
        .select_from(AnalyticsAd)
        .join(AnalyticsAccount, AnalyticsAd.account_id == AnalyticsAccount.id)
        .join(AnalyticsSource, AnalyticsAccount.source_id == AnalyticsSource.id),
        ctx.workspace_id,
        AnalyticsAd,
        AnalyticsAccount,
        AnalyticsSource,
    )
    if not all_users:
        q = q.where(AnalyticsSource.owner_id == ctx.user.id)
    if platform:
        q = q.where(AnalyticsSource.platform == platform)
    if account_id:
        q = q.where(AnalyticsAccount.external_id == account_id)
    if unlinked:
        q = q.where(AnalyticsAd.creative_asset_id.is_(None))
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    rows = ctx.db.execute(
        q.order_by(AnalyticsAd.imported_at.desc(), AnalyticsAd.id)
        .limit(limit)
        .offset(offset)
    )
    return page([_ad_json(ctx.db, *r, ctx.user) for r in rows], total, limit, offset)


@analytics_router.put("/ads/{ad_id}/creative")
def link_creative(
    ad_id: str,
    data: CreativeLink,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    ad = ctx.db.scalar(
        with_workspace(
            select(AnalyticsAd).where(AnalyticsAd.id == ad_id),
            ws_id,
            AnalyticsAd,
        ).with_for_update()
    )
    if not ad:
        problem(404, "NOT_FOUND", "Imported ad not found")
    account, source = account_owned(ctx.db, ws_id, user, ad.account_id)
    if ad.binding_revision != data.expected_revision:
        problem(409, "REVISION_CONFLICT", "This link changed; reload before editing")
    before = ad.creative_snapshot
    old_asset_id = ad.creative_asset_id
    asset = None
    if data.creative_asset_id:
        lock_asset(ctx.db, data.creative_asset_id)
        asset = ctx.db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == data.creative_asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if not asset or asset.archived_at or asset.analysis_status != "ready":
            problem(
                422, "CREATIVE_NOT_READY", "Select an analyzed, active library creative"
            )
    ad.creative_asset_id = asset.id if asset else None
    ad.creative_snapshot = (
        {**snapshot_creative_asset(asset), "name": asset.name} if asset else None
    )
    ad.binding_revision += 1
    ad.linked_by_id = user.id
    ad.linked_at = _now()
    details = {
        "before": before,
        "after": ad.creative_snapshot,
        "binding_revision": ad.binding_revision,
        "platform": source.platform,
        "account_id": account.external_id,
        "remote_ad_id": ad.external_id,
    }
    record_analytics_audit(ctx.db, ws_id, user.id, ad.id, "creative_linked", details)
    target = asset or (
        ctx.db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == old_asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if old_asset_id
        else None
    )
    if target:
        record_creative_event(
            ctx.db,
            target,
            user.id,
            "performance_linked",
            {"imported_ad_id": ad.id, **details},
            workspace_id=ws_id,
        )
    ctx.db.commit()
    return _ad_json(ctx.db, ad, account, source, user)


@analytics_router.get("/patterns")
def patterns(
    platform: Optional[Literal["meta", "google", "tiktok"]] = None,
    account_id: Optional[str] = Query(None, max_length=80),
    metric: Optional[PatternMetric] = None,
    days: Optional[int] = Query(None, ge=7, le=90),
    all_users: bool = False,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    scope(ctx.user, all_users)
    setting = pattern_options(ctx.db)
    if metric:
        setting.metric = metric
    if days:
        setting.days = days
    try:
        obs = collect_workspace_observations(
            ctx.db,
            ctx.workspace_id,
            ctx.user,
            setting,
            platform,
            account_id,
            all_users,
        )
        result = analyze_patterns(obs, setting)
    except ValueError as error:
        problem(422, "ANALYSIS_SCOPE", str(error))

    for field, model_cls, is_ws in (
        ("created_by_id", User, False),
        ("template_id", WinningAd, True),
        ("brand_id", Brand, True),
        ("product_id", Product, True),
    ):
        ids = {
            trait["value"]
            for item in result["data"]
            for trait in item["traits"]
            if trait["field"] == field
        }
        if not ids:
            continue
        stmt = select(model_cls).where(model_cls.id.in_(ids))
        if is_ws:
            stmt = with_workspace(stmt, ctx.workspace_id, model_cls)
        labels = {row.id: row.name for row in ctx.db.scalars(stmt)}
        for item in result["data"]:
            for trait in item["traits"]:
                if trait["field"] == field and trait["value"] in labels:
                    trait["label"] = labels[trait["value"]]

    result["pagination"] = {
        "total": len(result["data"]),
        "limit": 50,
        "offset": 0,
        "hasMore": False,
    }
    return result


@analytics_router.get("/report")
def report(
    platform: Optional[Literal["meta", "google", "tiktok"]] = None,
    account_id: Optional[str] = Query(None, max_length=80),
    days: int = Query(28, ge=7, le=90),
    all_users: bool = False,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    scope(ctx.user, all_users)
    setting = pattern_options(ctx.db)
    setting.days = days
    try:
        rows = collect_workspace_observations(
            ctx.db,
            ctx.workspace_id,
            ctx.user,
            setting,
            platform,
            account_id,
            all_users,
        )
    except ValueError as error:
        problem(422, "REPORT_SCOPE", str(error))

    now_val = _now()

    def in_window(item: dict[str, Any]) -> bool:
        today = now_val.astimezone(ZoneInfo(item["timezone"])).date()
        return (
            (today - timedelta(days=days - 1)).isoformat()
            <= item["report_date"]
            <= today.isoformat()
        )

    filtered = sorted(
        (r for r in rows if in_window(r)),
        key=lambda r: (r["report_date"], r["id"]),
        reverse=True,
    )
    return page(filtered[offset : offset + limit], len(filtered), limit, offset)


@analytics_router.get("/report-accounts")
def report_accounts(
    all_users: bool = False,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    scope(ctx.user, all_users)
    query = with_workspace(
        select(AnalyticsAccount, AnalyticsSource).join(AnalyticsSource),
        ctx.workspace_id,
        AnalyticsAccount,
        AnalyticsSource,
    )
    if not all_users:
        query = query.where(AnalyticsSource.owner_id == ctx.user.id)
    rows = {
        (source.platform, account.external_id): {
            "platform": source.platform,
            "external_id": account.external_id,
            "name": account.name,
        }
        for account, source in ctx.db.execute(query)
    }
    meta = with_workspace(
        select(ManagedAd.account_id).distinct(),
        ctx.workspace_id,
        ManagedAd,
    )
    if not all_users:
        meta = meta.where(ManagedAd.owner_id == ctx.user.id)
    for identity in ctx.db.scalars(meta):
        rows[("meta", identity)] = {
            "platform": "meta",
            "external_id": identity,
            "name": identity,
        }
    result = sorted(
        rows.values(), key=lambda r: (r["platform"], r["name"], r["external_id"])
    )
    return page(result, len(result), len(result), 0)
