"""Report views, Meta status/budget mutations, and managed-ad adoption routes for the delivery slice."""

from __future__ import annotations

from datetime import timedelta
import sys
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_permission
from app.database import engine
from app.delivery import docs
from app.delivery.budget import RequestDeferred
from app.delivery.mutations import (
    abort_mutation_intent,
    begin_mutation_intent,
    commit_confirmed_mutation,
    confirm_mutation_intent,
    find_replayed_mutation,
    lock_adoption_target,
    lock_mutation_object,
    mark_mutation_uncertain,
    mutation_fingerprint,
    normalize_meta_account_id,
    parse_strict_minor_int,
    validate_budget_guardrails,
    validate_numeric_id,
    verify_meta_account_access,
    verify_meta_object_account,
    verify_meta_object_type,
)
from app.delivery.provider import DeliveryProvider, ProviderError
from app.delivery.queue import utcnow
from app.delivery.schemas import (
    AdoptManagedAdRequest,
    ManagedAdCreativeLinkRequest,
    MetaBudgetMutationRequest,
    MetaStatusMutationRequest,
    ReportViewPayload,
)
from app.slices.analytics import AnalyticsAudit
from app.slices.creative_studio import (
    CreativeAsset,
    lock_asset,
    record_creative_event,
    snapshot_creative_asset,
)
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from .models import CampaignPreference, DeliverySync, ManagedAd
from .routes_http import DeliveryRoute, problem


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def _now():
    return _shim("app.delivery.api", "utcnow", utcnow)()


def _provider_cls():
    return _shim("app.delivery.api", "DeliveryProvider", DeliveryProvider)


mutations_router = APIRouter(route_class=DeliveryRoute)

MAX_SAVED_REPORT_VIEWS = 50
ADOPTION_BACKFILL_DAYS = 35

META_STATUS_READ_FIELDS = {
    "ad": "id,account_id,status,effective_status,adset_id,creative{id}",
    "adset": "id,account_id,status,effective_status,optimization_goal",
    "campaign": "id,account_id,status,effective_status,objective",
}

META_BUDGET_READ_FIELDS = {
    "adset": "id,account_id,daily_budget,lifetime_budget,optimization_goal",
    "campaign": "id,account_id,daily_budget,lifetime_budget,objective",
}


def _report_views_key(user_id: str) -> str:
    return f"user:{user_id}:report_views"


def _load_report_views(db: Session, user_id: str) -> list[dict]:
    pref = db.get(CampaignPreference, _report_views_key(user_id))
    if not pref or not isinstance(pref.settings, dict):
        return []
    views = pref.settings.get("views")
    return (
        [dict(v) for v in views if isinstance(v, dict) and v.get("id")]
        if isinstance(views, list)
        else []
    )


def _save_report_views(db: Session, user_id: str, views: list[dict]) -> None:
    key = _report_views_key(user_id)
    now_ts = _now()
    info = getattr(db, "info", None) or {}
    ws_id = info.get("_adstudio_rls_workspace_id") or "default"
    payload = {"views": views}
    db.execute(
        pg_insert(CampaignPreference)
        .values(id=key, workspace_id=ws_id, settings=payload, updated_at=now_ts)
        .on_conflict_do_update(
            index_elements=["id"],
            set_={"settings": payload, "updated_at": now_ts},
        )
    )
    db.commit()


def _load_views(db: Session, user_id: str) -> list[dict]:
    return _shim("app.delivery.api", "_load_report_views", _load_report_views)(
        db, user_id
    )


def _save_views(db: Session, user_id: str, views: list[dict]) -> None:
    _shim("app.delivery.api", "_save_report_views", _save_report_views)(
        db, user_id, views
    )


@mutations_router.get(
    "/report-views",
    responses={200: {"model": docs.DeliveryReportViewsResult}},
    description="Any active user. List the current user's saved reporting column views and optional default view ID.",
)
def list_report_views(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    views = _load_views(ctx.db, ctx.user.id)
    default_id = next((v["id"] for v in views if v.get("is_default")), None)
    return {"views": views, "default_view_id": default_id}


@mutations_router.post(
    "/report-views",
    responses={200: {"model": docs.DeliveryReportViewResult}, **docs.CONFLICT},
    description="Any active user with platform:write. Save a named reporting view (columns, date range, grouping, sort, filters). Setting is_default clears previous defaults for this user. Max 50 views per user.",
)
def create_report_view(
    payload: ReportViewPayload,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    views = _load_views(ctx.db, ctx.user.id)
    if len(views) >= MAX_SAVED_REPORT_VIEWS:
        problem(
            409,
            "VIEW_LIMIT_REACHED",
            f"You can save up to {MAX_SAVED_REPORT_VIEWS} reporting views. Delete an existing view first.",
        )
    if payload.is_default:
        for existing in views:
            existing["is_default"] = False
    now_iso = _now().isoformat()
    created = {
        "id": str(uuid4()),
        **payload.model_dump(),
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    views.append(created)
    _save_views(ctx.db, ctx.user.id, views)
    return created


@mutations_router.put(
    "/report-views/{view_id}",
    responses={200: {"model": docs.DeliveryReportViewResult}, **docs.NOT_FOUND},
    description="Any active user with platform:write. Update an existing saved reporting view owned by the current user.",
)
def update_report_view(
    view_id: str,
    payload: ReportViewPayload,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    views = _load_views(ctx.db, ctx.user.id)
    target = next((item for item in views if item["id"] == view_id), None)
    if target is None:
        problem(404, "NOT_FOUND", "Reporting view not found")
    if payload.is_default:
        for existing in views:
            existing["is_default"] = False
    target.update(payload.model_dump())
    target["updated_at"] = _now().isoformat()
    _save_views(ctx.db, ctx.user.id, views)
    return target


@mutations_router.delete(
    "/report-views/{view_id}",
    responses={200: {"model": docs.DeliveryReportViewDeleteResult}, **docs.NOT_FOUND},
    description="Any active user with platform:write. Delete a saved reporting view owned by the current user.",
)
def delete_report_view(
    view_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    views = _load_views(ctx.db, ctx.user.id)
    remaining = [item for item in views if item["id"] != view_id]
    if len(remaining) == len(views):
        problem(404, "NOT_FOUND", "Reporting view not found")
    _save_views(ctx.db, ctx.user.id, remaining)
    return {"id": view_id, "deleted": True}


def _meta_provider(
    db: Session, user: User, account_id: str, workspace_id: str
) -> DeliveryProvider:
    provider_cls = _provider_cls()
    try:
        try:
            provider = provider_cls.for_user(db, user.id, workspace_id=workspace_id)
        except TypeError:
            provider = provider_cls.for_user(db, user.id)
    except ProviderError as exc:
        problem(502, "FACEBOOK_READ_FAILED", str(exc))
    if hasattr(provider, "configure_budget"):
        provider.configure_budget(engine, account_id, "interactive")
    return provider


def _mutate_meta_status(
    db: Session,
    workspace_id: str,
    user: User,
    object_type: str,
    raw_object_id: str,
    data: MetaStatusMutationRequest,
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    object_id = validate_numeric_id(raw_object_id, f"fb_{object_type}_id")
    account = normalize_meta_account_id(data.account_id)
    fingerprint = mutation_fingerprint(
        {
            "platform": "meta",
            "action": "status_update",
            "object_type": object_type,
            "object_id": object_id,
            "account_id": account,
            "status": data.status,
            "reason": data.reason,
        }
    )
    replayed = find_replayed_mutation(db, user.id, data.request_key, fingerprint)
    if replayed is not None:
        return replayed

    provider = _meta_provider(db, user, account, ws_id)
    verify_meta_account_access(db, user, account, provider)

    try:
        remote = provider.get_meta_object(
            object_id, META_STATUS_READ_FIELDS[object_type]
        )
    except ProviderError as exc:
        if getattr(exc, "error_code", None) == 100:
            problem(404, "NOT_FOUND", f"Meta {object_type} not found in this ad account")
        problem(502, "FACEBOOK_READ_FAILED", str(exc))

    verify_meta_object_type(remote, object_type)
    verify_meta_object_account(remote, account)
    previous_status = remote.get("status") or remote.get("effective_status")

    intent = begin_mutation_intent(
        db,
        platform="meta",
        owner_id=user.id,
        actor_id=user.id,
        account_id=account,
        object_type=object_type,
        object_id=object_id,
        action="status_update",
        request_key=data.request_key,
        request_hash=fingerprint,
        reason=data.reason,
        previous_status=previous_status,
        new_status=data.status,
        workspace_id=ws_id,
    )

    try:
        provider.update_meta_object(object_id, {"status": data.status})
    except ProviderError as exc:
        if getattr(exc, "permanent", False) and not getattr(exc, "uncertain", False):
            abort_mutation_intent(db, intent)
            problem(502, "FACEBOOK_WRITE_FAILED", str(exc))
        mark_mutation_uncertain(db, intent)
        problem(502, "FACEBOOK_WRITE_UNKNOWN", str(exc))
    except RequestDeferred:
        abort_mutation_intent(db, intent)
        raise

    now_ts = _now()
    observed_effective = None
    try:
        refreshed = provider.get_meta_object(
            object_id, "id,status,effective_status"
        )
        if isinstance(refreshed, dict) and refreshed.get("effective_status"):
            observed_effective = str(refreshed["effective_status"])
    except (ProviderError, RequestDeferred):
        observed_effective = None

    if object_type == "ad":
        managed = db.scalar(
            with_workspace(
                select(ManagedAd).where(
                    ManagedAd.account_id == account,
                    ManagedAd.fb_ad_id == object_id,
                ),
                ws_id,
                ManagedAd,
            )
        )
        if managed is not None:
            managed.effective_status = observed_effective
            managed.status_synced_at = now_ts if observed_effective is not None else None
            if observed_effective is None:
                status_sync = db.scalar(
                    with_workspace(
                        select(DeliverySync).where(
                            DeliverySync.owner_id == (managed.owner_id or user.id),
                            DeliverySync.account_id == account,
                            DeliverySync.kind == "status",
                        ),
                        ws_id,
                        DeliverySync,
                    )
                )
                if status_sync is not None and status_sync.status == "idle":
                    status_sync.next_run_at = min(status_sync.next_run_at, now_ts)

    response_payload = {
        "object_type": object_type,
        "object_id": object_id,
        "account_id": account,
        "previous_status": previous_status,
        "status": data.status,
        "effective_status": observed_effective,
        "request_key": data.request_key,
        "replayed": False,
        "updated_at": now_ts.isoformat().replace("+00:00", "Z"),
    }
    confirm_mutation_intent(
        db,
        intent,
        response_payload=response_payload,
        new_status=data.status,
    )
    replayed_on_commit = commit_confirmed_mutation(
        db,
        intent,
        write_unknown_code="FACEBOOK_WRITE_UNKNOWN",
        owner_id=user.id,
        request_key=data.request_key,
        fingerprint=fingerprint,
    )
    return replayed_on_commit if replayed_on_commit is not None else response_payload


def _mutate_meta_budget(
    db: Session,
    workspace_id: str,
    user: User,
    object_type: str,
    raw_object_id: str,
    data: MetaBudgetMutationRequest,
) -> dict:
    ws_id = require_workspace_id(workspace_id)
    object_id = validate_numeric_id(raw_object_id, f"fb_{object_type}_id")
    account = normalize_meta_account_id(data.account_id)
    fingerprint = mutation_fingerprint(
        {
            "platform": "meta",
            "action": "budget_update",
            "object_type": object_type,
            "object_id": object_id,
            "account_id": account,
            "daily_budget_minor": data.daily_budget_minor,
            "reason": data.reason,
            "confirm_large_delta": data.confirm_large_delta,
        }
    )
    replayed = find_replayed_mutation(db, user.id, data.request_key, fingerprint)
    if replayed is not None:
        return replayed

    provider = _meta_provider(db, user, account, ws_id)
    verify_meta_account_access(db, user, account, provider)
    lock_mutation_object(db, "meta", account, object_type, object_id)

    try:
        remote = provider.get_meta_object(
            object_id, META_BUDGET_READ_FIELDS[object_type]
        )
        account_meta = provider.account_budget_info(account)
    except ProviderError as exc:
        if getattr(exc, "error_code", None) == 100:
            problem(404, "NOT_FOUND", f"Meta {object_type} not found in this ad account")
        problem(502, "FACEBOOK_READ_FAILED", str(exc))

    verify_meta_object_type(remote, object_type)
    verify_meta_object_account(remote, account)

    lifetime_budget = parse_strict_minor_int(
        remote.get("lifetime_budget"),
        label="lifetime_budget",
        required=False,
        error_code="FACEBOOK_READ_FAILED",
    )
    if (
        lifetime_budget is not None
        and lifetime_budget > 0
        and remote.get("daily_budget") in (None, "", "0", 0)
    ):
        problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            f"Meta {object_type} uses a lifetime budget; daily budget updates are not supported",
        )
    previous_budget = parse_strict_minor_int(
        remote.get("daily_budget"),
        label="daily_budget",
        required=True,
        error_code="FACEBOOK_READ_FAILED",
    )
    if previous_budget == 0:
        problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            f"Meta {object_type} does not have an active daily budget (it may be managed at campaign level)",
        )
    min_daily_budget = parse_strict_minor_int(
        (account_meta or {}).get("min_daily_budget"),
        label="min_daily_budget",
        required=False,
        error_code="FACEBOOK_READ_FAILED",
    )

    from app.core.config import settings

    validate_budget_guardrails(
        new_budget_minor=data.daily_budget_minor,
        previous_budget_minor=previous_budget,
        min_daily_budget_minor=min_daily_budget,
        confirm_large_delta=data.confirm_large_delta,
        max_daily_budget_minor=settings.MAX_DAILY_BUDGET_CENTS,
    )

    intent = begin_mutation_intent(
        db,
        platform="meta",
        owner_id=user.id,
        actor_id=user.id,
        account_id=account,
        object_type=object_type,
        object_id=object_id,
        action="budget_update",
        request_key=data.request_key,
        request_hash=fingerprint,
        reason=data.reason,
        previous_budget_minor=previous_budget,
        new_budget_minor=data.daily_budget_minor,
        workspace_id=ws_id,
    )

    try:
        provider.update_meta_object(
            object_id, {"daily_budget": str(data.daily_budget_minor)}
        )
    except ProviderError as exc:
        if getattr(exc, "permanent", False) and not getattr(exc, "uncertain", False):
            abort_mutation_intent(db, intent)
            problem(502, "FACEBOOK_WRITE_FAILED", str(exc))
        mark_mutation_uncertain(db, intent)
        problem(502, "FACEBOOK_WRITE_UNKNOWN", str(exc))
    except RequestDeferred:
        abort_mutation_intent(db, intent)
        raise

    now_ts = _now()
    response_payload = {
        "object_type": object_type,
        "object_id": object_id,
        "account_id": account,
        "previous_budget_minor": previous_budget,
        "daily_budget_minor": data.daily_budget_minor,
        "min_daily_budget_minor": min_daily_budget,
        "request_key": data.request_key,
        "replayed": False,
        "updated_at": now_ts.isoformat().replace("+00:00", "Z"),
    }
    confirm_mutation_intent(
        db,
        intent,
        response_payload=response_payload,
        new_budget_minor=data.daily_budget_minor,
    )
    replayed_on_commit = commit_confirmed_mutation(
        db,
        intent,
        write_unknown_code="FACEBOOK_WRITE_UNKNOWN",
        owner_id=user.id,
        request_key=data.request_key,
        fingerprint=fingerprint,
    )
    return replayed_on_commit if replayed_on_commit is not None else response_payload


@mutations_router.post(
    "/meta/ads/{fb_ad_id}/status",
    responses={
        200: {"model": docs.DeliveryMetaStatusMutationResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Idempotently pause or activate a Meta ad, updating ManagedAd.effective_status when tracked and recording an audit row.",
)
def mutate_meta_ad_status(
    fb_ad_id: str,
    data: MetaStatusMutationRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return _mutate_meta_status(ctx.db, ctx.workspace_id, user, "ad", fb_ad_id, data)


@mutations_router.post(
    "/meta/adsets/{fb_adset_id}/status",
    responses={
        200: {"model": docs.DeliveryMetaStatusMutationResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Idempotently pause or activate a Meta ad set and record an audit row.",
)
def mutate_meta_adset_status(
    fb_adset_id: str,
    data: MetaStatusMutationRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return _mutate_meta_status(ctx.db, ctx.workspace_id, user, "adset", fb_adset_id, data)


@mutations_router.post(
    "/meta/campaigns/{fb_campaign_id}/status",
    responses={
        200: {"model": docs.DeliveryMetaStatusMutationResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Idempotently pause or activate a Meta campaign and record an audit row.",
)
def mutate_meta_campaign_status(
    fb_campaign_id: str,
    data: MetaStatusMutationRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return _mutate_meta_status(
        ctx.db, ctx.workspace_id, user, "campaign", fb_campaign_id, data
    )


@mutations_router.patch(
    "/meta/adsets/{fb_adset_id}/budget",
    responses={
        200: {"model": docs.DeliveryMetaBudgetMutationResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Idempotently update a Meta ad set daily budget in integer minor units with minimum-budget and 50% delta guardrails.",
)
def mutate_meta_adset_budget(
    fb_adset_id: str,
    data: MetaBudgetMutationRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return _mutate_meta_budget(ctx.db, ctx.workspace_id, user, "adset", fb_adset_id, data)


@mutations_router.patch(
    "/meta/campaigns/{fb_campaign_id}/budget",
    responses={
        200: {"model": docs.DeliveryMetaBudgetMutationResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Idempotently update a Meta campaign daily budget in integer minor units with minimum-budget and 50% delta guardrails.",
)
def mutate_meta_campaign_budget(
    fb_campaign_id: str,
    data: MetaBudgetMutationRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return _mutate_meta_budget(
        ctx.db, ctx.workspace_id, user, "campaign", fb_campaign_id, data
    )


def _managed_ad_json(
    ad: ManagedAd,
    *,
    adopted: Optional[bool] = None,
    sync_coalesced: Optional[bool] = None,
) -> dict:
    payload = {
        "id": ad.id,
        "job_id": ad.job_id,
        "source_kind": ad.source_kind,
        "owner_id": ad.owner_id,
        "account_id": ad.account_id,
        "fb_ad_id": ad.fb_ad_id,
        "fb_adset_id": ad.fb_adset_id,
        "fb_creative_id": ad.fb_creative_id,
        "name": ad.name,
        "effective_status": ad.effective_status,
        "status_synced_at": ad.status_synced_at,
        "creative_asset_id": ad.creative_asset_id,
        "creative_snapshot": ad.creative_snapshot,
        "binding_revision": ad.binding_revision,
        "linked_by_id": ad.linked_by_id,
        "linked_at": ad.linked_at,
        "created_at": ad.created_at,
    }
    if adopted is not None:
        payload["adopted"] = adopted
    if sync_coalesced is not None:
        payload["sync_coalesced"] = sync_coalesced
    return payload


def _is_perf_sync_active(
    db: Session, workspace_id: str, owner_id: str, account_id: str
) -> bool:
    now_ts = _now()
    perf_sync = db.scalar(
        with_workspace(
            select(DeliverySync).where(
                DeliverySync.owner_id == owner_id,
                DeliverySync.account_id == account_id,
                DeliverySync.kind == "performance",
            ),
            workspace_id,
            DeliverySync,
        )
    )
    if perf_sync is None:
        return False
    return perf_sync.status in {"waiting", "deferred", "retry_wait", "running"} or (
        perf_sync.status == "idle" and perf_sync.next_run_at <= now_ts
    )


def _ensure_delivery_syncs(
    db: Session, workspace_id: str, owner_id: str, account_id: str
) -> bool:
    """Schedule a guaranteed 35-day backfill for a newly adopted ad without bypassing failed-sync limits."""
    ws_id = require_workspace_id(workspace_id)
    now_ts = _now()
    target_since = now_ts.date() - timedelta(days=ADOPTION_BACKFILL_DAYS - 1)
    for kind in ["status", "performance"]:
        values = dict(
            workspace_id=ws_id,
            owner_id=owner_id,
            account_id=account_id,
            kind=kind,
            next_run_at=now_ts,
        )
        if kind == "performance":
            values["backfill_since"] = target_since
            values["backfill_requested_at"] = now_ts
        db.execute(
            pg_insert(DeliverySync)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_delivery_sync")
        )
    perf_sync = db.scalar(
        with_workspace(
            select(DeliverySync).where(
                DeliverySync.owner_id == owner_id,
                DeliverySync.account_id == account_id,
                DeliverySync.kind == "performance",
            ),
            ws_id,
            DeliverySync,
        )
    )
    if perf_sync is None:
        return False
    if perf_sync.backfill_since is None or target_since < perf_sync.backfill_since:
        perf_sync.backfill_since = target_since
    perf_sync.backfill_requested_at = now_ts
    if perf_sync.status == "failed":
        return False
    if perf_sync.status in {"waiting", "deferred", "retry_wait", "running"} or (
        perf_sync.status == "idle" and perf_sync.next_run_at <= now_ts
    ):
        return True
    perf_sync.next_run_at = now_ts
    return False


@mutations_router.post(
    "/managed-ads/adopt",
    responses={
        200: {"model": docs.DeliveryManagedAdResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Requires platform:write and campaigns:write. Explicitly adopt an existing Meta ad into ManagedAd tracking (with optional analyzed creative asset) and schedule/coalesce 35-day performance backfill.",
)
def adopt_managed_ad(
    data: AdoptManagedAdRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    ws_id = require_workspace_id(ctx.workspace_id)
    account = normalize_meta_account_id(data.account_id)
    provider = _meta_provider(db, user, account, ws_id)
    verify_meta_account_access(db, user, account, provider)

    try:
        remote = provider.ad_status(data.fb_ad_id)
    except ProviderError as exc:
        if getattr(exc, "error_code", None) == 100:
            problem(404, "NOT_FOUND", "Meta ad not found")
        problem(502, "FACEBOOK_READ_FAILED", str(exc))

    if str(remote.get("id") or "") != data.fb_ad_id:
        problem(404, "NOT_FOUND", "Meta ad not found")
    verify_meta_object_type(remote, "ad")
    verify_meta_object_account(remote, account)

    fb_adset_id = str(remote.get("adset_id") or "").strip()
    fb_creative_id = str((remote.get("creative") or {}).get("id") or "").strip()
    if not fb_adset_id or not fb_creative_id:
        problem(
            502,
            "FACEBOOK_READ_FAILED",
            "Meta ad metadata is missing required adset_id or creative.id",
        )

    lock_adoption_target(db, account, data.fb_ad_id)
    existing = db.scalar(
        with_workspace(
            select(ManagedAd)
            .where(ManagedAd.account_id == account, ManagedAd.fb_ad_id == data.fb_ad_id)
            .with_for_update(),
            ws_id,
            ManagedAd,
        )
    )
    if existing is not None:
        if not user.has_role("admin") and existing.owner_id != user.id:
            problem(404, "NOT_FOUND", "Managed ad not found")
        coalesced = _is_perf_sync_active(db, ws_id, existing.owner_id or user.id, account)
        return _managed_ad_json(existing, adopted=False, sync_coalesced=coalesced)

    asset = None
    frozen_snapshot = None
    if data.creative_asset_id:
        _shim("app.creatives.service", "lock_asset", lock_asset)(
            db, data.creative_asset_id
        )
        asset = db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == data.creative_asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if not asset or asset.archived_at or asset.analysis_status != "ready":
            problem(
                422,
                "CREATIVE_NOT_READY",
                "Select an analyzed, active library creative",
            )
        frozen_snapshot = snapshot_creative_asset(asset)

    now_ts = _now()
    managed = ManagedAd(
        workspace_id=ws_id,
        job_id=None,
        source_kind="external_adopted",
        owner_id=user.id,
        account_id=account,
        fb_ad_id=data.fb_ad_id,
        fb_adset_id=fb_adset_id,
        fb_creative_id=fb_creative_id,
        name=str(remote.get("name") or f"Ad {data.fb_ad_id}")[:200],
        effective_status=remote.get("effective_status"),
        status_synced_at=now_ts,
        creative_asset_id=asset.id if asset else None,
        creative_snapshot=frozen_snapshot,
        binding_revision=1 if asset else 0,
        linked_by_id=user.id if asset else None,
        linked_at=now_ts if asset else None,
    )
    try:
        if hasattr(db, "begin_nested"):
            with db.begin_nested():
                db.add(managed)
                db.flush()
        else:
            db.add(managed)
            db.flush()
    except IntegrityError:
        existing = db.scalar(
            with_workspace(
                select(ManagedAd).where(
                    ManagedAd.account_id == account, ManagedAd.fb_ad_id == data.fb_ad_id
                ),
                ws_id,
                ManagedAd,
            )
        )
        if existing is None or (
            not user.has_role("admin") and existing.owner_id != user.id
        ):
            problem(404, "NOT_FOUND", "Managed ad not found")
        coalesced = _is_perf_sync_active(db, ws_id, existing.owner_id or user.id, account)
        return _managed_ad_json(existing, adopted=False, sync_coalesced=coalesced)

    coalesced = _ensure_delivery_syncs(db, ws_id, user.id, account)
    db.add(
        AnalyticsAudit(
            workspace_id=ws_id,
            actor_id=user.id,
            subject_id=managed.id,
            action="meta_ad_adopted",
            details={
                "account_id": account,
                "fb_ad_id": data.fb_ad_id,
                "creative_asset_id": managed.creative_asset_id,
                "binding_revision": managed.binding_revision,
            },
        )
    )
    if asset is not None:
        record_creative_event(
            db,
            asset,
            user.id,
            "performance_linked",
            {
                "managed_ad_id": managed.id,
                "account_id": account,
                "fb_ad_id": data.fb_ad_id,
                "binding_revision": managed.binding_revision,
            },
            workspace_id=ws_id,
        )
    db.commit()
    return _managed_ad_json(managed, adopted=True, sync_coalesced=coalesced)


@mutations_router.put(
    "/managed-ads/{managed_ad_id}/creative",
    responses={
        200: {"model": docs.DeliveryManagedAdResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
    },
    description="Requires platform:write and campaigns:write. Bind or update the creative asset snapshot on a managed Meta ad with optimistic locking on binding_revision.",
)
def link_managed_ad_creative(
    managed_ad_id: str,
    data: ManagedAdCreativeLinkRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    ws_id = require_workspace_id(ctx.workspace_id)
    managed = db.scalar(
        with_workspace(
            select(ManagedAd).where(ManagedAd.id == managed_ad_id).with_for_update(),
            ws_id,
            ManagedAd,
        )
    )
    if managed is None or (not user.has_role("admin") and managed.owner_id != user.id):
        problem(404, "NOT_FOUND", "Managed ad not found")
    if managed.binding_revision != data.expected_revision:
        problem(409, "REVISION_CONFLICT", "This link changed; reload before editing")

    before = managed.creative_snapshot
    old_asset_id = managed.creative_asset_id
    asset = None
    if data.creative_asset_id:
        _shim("app.creatives.service", "lock_asset", lock_asset)(
            db, data.creative_asset_id
        )
        asset = db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == data.creative_asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if not asset or asset.archived_at or asset.analysis_status != "ready":
            problem(
                422,
                "CREATIVE_NOT_READY",
                "Select an analyzed, active library creative",
            )

    now_ts = _now()
    managed.creative_asset_id = asset.id if asset else None
    managed.creative_snapshot = snapshot_creative_asset(asset) if asset else None
    managed.binding_revision += 1
    managed.linked_by_id = user.id
    managed.linked_at = now_ts

    details = {
        "before": before,
        "after": managed.creative_snapshot,
        "binding_revision": managed.binding_revision,
        "platform": "meta",
        "account_id": managed.account_id,
        "fb_ad_id": managed.fb_ad_id,
    }
    db.add(
        AnalyticsAudit(
            workspace_id=ws_id,
            actor_id=user.id,
            subject_id=managed.id,
            action="creative_linked",
            details=details,
        )
    )
    target = asset or (
        db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == old_asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if old_asset_id
        else None
    )
    if target is not None:
        record_creative_event(
            db,
            target,
            user.id,
            "performance_linked",
            {"managed_ad_id": managed.id, **details},
            workspace_id=ws_id,
        )
    db.commit()
    return _managed_ad_json(managed)
