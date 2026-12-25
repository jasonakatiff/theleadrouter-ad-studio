from datetime import timedelta
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Date, DateTime, cast, literal, func, select, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import get_current_active_user, require_permission, require_role
from app.database import get_db, engine
from app.models import CampaignPreference, FacebookAdSet, GeneratedAd, User
from app.delivery import config, docs
from app.delivery.models import (
    AdInsight,
    DeliveryJob,
    DeliveryNotification,
    DeliverySettings,
    DeliverySync,
    ManagedAd,
    StagedInsight,
)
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
    verify_meta_account_access_for_enqueue,
    verify_meta_object_account,
    verify_meta_object_type,
)
from app.core.config import settings
from app.delivery.provider import DeliveryProvider, ProviderError, matches_job
from app.delivery.queue import enqueue, get_settings, persist_ad, utcnow, worker_session
from app.delivery.schemas import (
    AdoptManagedAdRequest,
    DeliveryConfig,
    LaunchRequest,
    ManagedAdCreativeLinkRequest,
    MetaBudgetMutationRequest,
    MetaStatusMutationRequest,
    ReconcileRequest,
    ReportViewPayload,
    ResolveEarlyRequest,
    RetryRequest,
)
from app.delivery.recovery import retry_job
from app.delivery.budget import RequestDeferred


class DeliveryRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handle(request):
            try:
                return await original(request)
            except RequestDeferred as error:
                return JSONResponse(
                    status_code=429,
                    headers={
                        "Retry-After": str(
                            max(1, int((error.until - utcnow()).total_seconds()) + 1)
                        )
                    },
                    content={
                        "error": {
                            "code": "REQUEST_BUDGET_BUSY",
                            "message": "Request budget is busy; work has been deferred.",
                            "details": None,
                        }
                    },
                )
            except HTTPException as error:
                content = (
                    error.detail
                    if isinstance(error.detail, dict) and "error" in error.detail
                    else {
                        "error": {
                            "code": "REQUEST_FAILED",
                            "message": str(error.detail),
                            "details": None,
                        }
                    }
                )
                return JSONResponse(
                    status_code=error.status_code,
                    content=content,
                    headers=error.headers,
                )
            except RequestValidationError as error:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": "; ".join(
                                item["msg"].removeprefix("Value error, ")
                                for item in error.errors()
                            ),
                            "details": [
                                {
                                    "field": ".".join(
                                        str(part) for part in item["loc"]
                                    ),
                                    "message": item["msg"],
                                }
                                for item in error.errors()
                            ],
                        }
                    },
                )

        return handle


router = APIRouter(route_class=DeliveryRoute, responses=docs.ERROR_RESPONSES)


def problem(status, code, message):
    raise HTTPException(
        status, detail={"error": {"code": code, "message": message, "details": None}}
    )


def page(data, total, limit, offset):
    return {
        "data": data,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": offset + limit < total,
        },
    }


def job_json(job):
    return {
        key: getattr(job, key)
        for key in [
            "id",
            "owner_id",
            "name",
            "account_id",
            "kind",
            "status",
            "stage",
            "results",
            "created_at",
            "updated_at",
            "post_started_at",
            "finished_at",
            "error_message",
            "error_code",
            "provider_error_code",
            "provider_error_subcode",
            "retry_allowed",
            "failure_id",
            "write_failures",
            "available_at",
            "generated_ad_id",
            "creative_asset_id",
            "creative_snapshot",
        ]
    }


def visible_jobs(user):
    statement = select(DeliveryJob)
    return (
        statement
        if user.has_role("admin")
        else statement.where(DeliveryJob.owner_id == user.id)
    )


def owned_job(db, user, job_id, lock=False):
    statement = visible_jobs(user).where(DeliveryJob.id == job_id)
    job = db.scalar(statement.with_for_update() if lock else statement)
    if not job:
        problem(404, "NOT_FOUND", "Posting job not found")
    return job


@router.get(
    "/settings",
    responses={200: {"model": docs.DeliverySettingsResult}},
    description="Any active user. Read effective config, current defaults and UTC worker heartbeats. "
    "The enabled flag describes this API process; heartbeats cover the shared workers.",
)
def read_settings(
    db: Session = Depends(get_db), user: User = Depends(get_current_active_user)
):
    settings = get_settings(db)
    db.commit()
    return {
        "config": {key: getattr(settings, key) for key in DeliveryConfig.model_fields},
        "defaults": DeliveryConfig().model_dump(),
        "posting_heartbeat": settings.posting_heartbeat,
        "sync_heartbeat": settings.sync_heartbeat,
        "worker_enabled_on_this_server": config.WORKER_ENABLED,
    }


@router.put(
    "/settings",
    responses={200: {"model": docs.DeliveryConfigResult}},
    description="Admin only. Replace the shared configuration across buyers and replicas. "
    "Omitted fields reset to schema defaults: GET first, edit config, then PUT the full object. "
    "Running provider requests finish; pause prevents subsequent posting work. "
    "Both cadence and rolling-window limits count final-ad attempts, including retries. "
    "Separate request budgets cover Meta transport calls. Idle import schedules are recalculated.",
)
def update_settings(
    data: DeliveryConfig,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    settings = get_settings(db)
    for key, value in data.model_dump().items():
        setattr(settings, key, value)
    now = utcnow()
    for sync in db.scalars(select(DeliverySync).where(DeliverySync.status == "idle")):
        interval = (
            data.status_interval_seconds
            if sync.kind == "status"
            else data.performance_interval_seconds
        )
        sync.next_run_at = (
            max(now, sync.last_success_at + timedelta(seconds=interval))
            if sync.last_success_at
            else now
        )
        if sync.kind == "performance":
            correction_due = (sync.last_reconciled_at or now) + timedelta(
                hours=data.reconcile_interval_hours
            )
            sync.next_run_at = min(sync.next_run_at, max(now, correction_due))
    db.commit()
    return {"config": data.model_dump()}


@router.post(
    "/launches",
    status_code=202,
    responses={202: {"model": docs.DeliveryJobResult}, **docs.CONFLICT},
    description="Requires campaigns:write. Queue durable media/creative/ad creation. "
    "local_adset_id is a saved application ad-set ID with a Facebook identity. "
    "New launches require creative_asset_id for analyzed, unarchived saved media matching the body. "
    "The server freezes creator/metadata provenance; pre-release key replays retain compatibility. "
    "request_key is unique per buyer across both submission APIs: reuse the same key and "
    "payload after a lost response. A changed payload or 1,000 pending jobs yields "
    "SUBMISSION_CONFLICT. HTTP 202 confirms receipt; poll the job for completion. "
    "Default status is PAUSED; ACTIVE is allowed through this API.",
)
def launch(
    data: LaunchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    adset = db.get(FacebookAdSet, data.local_adset_id)
    if not adset or not adset.fb_adset_id:
        problem(422, "ADSET_REQUIRED", "Save the Facebook ad set before queueing ads")
    if (
        adset.created_by_id
        and adset.created_by_id != user.id
        and not user.has_role("admin")
    ):
        problem(403, "ADSET_OWNER_REQUIRED", "Ad set belongs to another buyer")
    account_id = verify_meta_account_access_for_enqueue(db, user, data.account_id)
    from app.creatives.models import CreativeAsset
    from app.creatives.service import lock_asset, snapshot

    if not data.creative_asset_id:
        previous = db.scalar(
            select(DeliveryJob).where(
                DeliveryJob.owner_id == user.id,
                DeliveryJob.request_key == data.request_key,
            )
        )
        if previous and not previous.creative_asset_id:
            payload = data.model_dump(
                mode="json", exclude={"request_key", "account_id", "creative_asset_id"}
            )
            payload["adset_id"] = adset.fb_adset_id
            try:
                return job_json(
                    enqueue(
                        db,
                        user.id,
                        data.request_key,
                        account_id,
                        "launch",
                        payload,
                    )
                )
            except ValueError as error:
                db.rollback()
                problem(409, "SUBMISSION_CONFLICT", str(error))
        problem(
            422,
            "CREATIVE_REQUIRED",
            "Select saved creative before starting a new launch",
        )
    lock_asset(db, data.creative_asset_id)
    asset = db.get(CreativeAsset, data.creative_asset_id)
    if not asset or asset.analysis_status != "ready" or asset.archived_at:
        problem(
            422,
            "CREATIVE_NOT_READY",
            "Select a saved creative and complete its metadata analysis before launch",
        )
    if (
        str(data.media_url) != asset.media_url
        or data.media_type != asset.media_type
        or (data.generated_ad_id and data.generated_ad_id != asset.generated_ad_id)
    ):
        problem(
            422,
            "CREATIVE_MISMATCH",
            "Launch media must match the selected saved creative",
        )
    payload = data.model_dump(mode="json", exclude={"request_key", "account_id"})
    payload["adset_id"] = adset.fb_adset_id
    payload["generated_ad_id"] = asset.generated_ad_id
    payload["thumbnail_url"] = asset.thumbnail_url
    payload["creative_snapshot"] = snapshot(asset)
    try:
        job = enqueue(db, user.id, data.request_key, account_id, "launch", payload)
    except ValueError as error:
        db.rollback()
        problem(409, "SUBMISSION_CONFLICT", str(error))
    return job_json(job)


@router.get(
    "/jobs",
    responses={200: {"model": docs.DeliveryList[docs.DeliveryJobResult]}},
    description="Own jobs only; admins see all buyers. Newest first. Optional job_id "
    "filters to one exact job. Polling reads the local database, without a Facebook request.",
)
def jobs(
    job_id: Optional[str] = Query(None, max_length=36),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    statement = visible_jobs(user)
    if job_id:
        statement = statement.where(DeliveryJob.id == job_id)
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    data = db.scalars(
        statement.order_by(DeliveryJob.created_at.desc(), DeliveryJob.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return page([job_json(job) for job in data], total, limit, offset)


@router.get(
    "/jobs/{job_id}",
    responses={200: {"model": docs.DeliveryJobResult}, **docs.NOT_FOUND},
    description="Owner or admin. Read progress and confirmed object IDs. succeeded means "
    "the ad was created and saved locally; it does not mean Meta approval or active delivery. "
    "An automatic retry remains queued until available_at. needs_reconciliation stops writes.",
)
def job_details(
    job_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    return job_json(owned_job(db, user, job_id))


@router.post(
    "/jobs/{job_id}/cancel",
    responses={
        200: {"model": docs.DeliveryJobResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
    },
    description="Owner or admin. No body. Cancel only a queued job; other states return "
    "NOT_CANCELLABLE. Confirmed media/creative objects are preserved.",
)
def cancel(
    job_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    job = owned_job(db, user, job_id, lock=True)
    if job.status != "queued":
        problem(409, "NOT_CANCELLABLE", "Only queued jobs can be cancelled")
    job.status, job.finished_at = "cancelled", utcnow()
    db.commit()
    return job_json(job)


@router.post(
    "/jobs/{job_id}/retry",
    responses={
        200: {"model": docs.DeliveryJobResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
    },
    description="Owner or admin with campaigns:write. Requires failed status, retry_allowed=true "
    "and the current failure_id. Requeues the same job and preserves confirmed object IDs. "
    "Resets counters for a new bounded cycle. Stale/duplicate retries, unknown outcomes or "
    "an existing ad_id return NOT_RETRYABLE. After a timeout, GET the job before retrying.",
)
def retry_posting(
    job_id: str,
    data: RetryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    job = owned_job(db, user, job_id, lock=True)
    try:
        retry_job(db, job, str(data.failure_id))
    except ValueError as error:
        problem(409, "NOT_RETRYABLE", str(error))
    return job_json(job)


def visible_notifications(user):
    statement = (
        select(DeliveryNotification)
        .join(DeliveryJob)
        .where(
            DeliveryNotification.user_id == user.id,
            DeliveryNotification.failure_id == DeliveryJob.failure_id,
            DeliveryJob.status.in_(["failed", "needs_reconciliation"]),
        )
    )
    return (
        statement
        if user.has_role("admin")
        else statement.where(DeliveryJob.owner_id == user.id)
    )


@router.get(
    "/notifications",
    responses={200: {"model": docs.DeliveryList[docs.DeliveryNotificationResult]}},
    description="Current recipient's unread, unresolved posting failures, newest first. "
    "Admins also receive their own copies. Requeued/resolved jobs leave this list. "
    "Role revocation removes access to other buyers' notices. In-app only; no email or Slack.",
)
def notifications(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    statement = visible_notifications(user).where(
        DeliveryNotification.read_at.is_(None)
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    records = db.execute(
        statement.add_columns(DeliveryJob.name, DeliveryJob.status)
        .order_by(DeliveryNotification.created_at.desc(), DeliveryNotification.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return page(
        [
            dict(
                id=n.id,
                job_id=n.job_id,
                name=name,
                status=status,
                message=n.message,
                created_at=n.created_at,
                read_at=n.read_at,
            )
            for n, name, status in records
        ],
        total,
        limit,
        offset,
    )


@router.post(
    "/notifications/{notification_id}/read",
    responses={200: {"model": docs.DeliveryNotificationReadResult}, **docs.NOT_FOUND},
    description="Current recipient only. No body. Acknowledge this recipient's copy without "
    "changing the job or other recipients. Repeating while the failure remains current "
    "returns the original read_at; a resolved or inaccessible notice returns NOT_FOUND.",
)
def read_notification(
    notification_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    notice = db.scalar(
        visible_notifications(user).where(DeliveryNotification.id == notification_id)
    )
    if not notice:
        problem(404, "NOT_FOUND", "Posting notification not found")
    notice.read_at = notice.read_at or utcnow()
    db.commit()
    return {"id": notice.id, "read_at": notice.read_at}


@router.get(
    "/jobs/{job_id}/candidates",
    responses={
        200: {"model": docs.DeliveryList[docs.DeliveryCandidate]},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Admin only; needs_reconciliation at stage ad, otherwise NOT_RECONCILABLE. "
    "Read Facebook candidates with the exact launch marker, account, ad set and creative. "
    "Returns all verified matches in one envelope (limit equals count, including zero). "
    "Lookup is bounded to 20 pages/120 seconds. Empty results do not prove no ad exists.",
)
def candidates(
    job_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    job = owned_job(db, user, job_id)
    if job.status != "needs_reconciliation" or job.stage != "ad":
        problem(409, "NOT_RECONCILABLE", "This job is not awaiting ad reconciliation")
    try:
        provider = DeliveryProvider.for_user(db, job.owner_id)
        if hasattr(provider, "configure_budget"):
            provider.configure_budget(engine, job.account_id, "interactive")
        found = provider.reconciliation_candidates(job)
    except ProviderError:
        problem(
            502, "FACEBOOK_READ_FAILED", "Could not complete the Facebook ad lookup"
        )
    return page(found, len(found), len(found), 0)


@router.post(
    "/jobs/{job_id}/reconcile",
    responses={
        200: {"model": docs.DeliveryJobResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
        **docs.PROVIDER_READ_ERROR,
    },
    description="Admin only. Link a verified existing Facebook ad; creates no new Meta object. "
    "Requires needs_reconciliation at stage ad. Returns IDENTITY_MISMATCH unless account, "
    "ad set, creative and launch marker match. WORKER_BUSY means try again after the active "
    "posting operation. Linking saves the local identity and starts managed-ad imports.",
)
def reconcile(
    job_id: str, data: ReconcileRequest, user: User = Depends(require_role("admin"))
):
    with worker_session(engine, "posting") as db:
        if db is None:
            problem(
                409,
                "WORKER_BUSY",
                "A posting operation is in progress; try again shortly",
            )
        job = owned_job(db, user, job_id, lock=True)
        if job.status != "needs_reconciliation" or job.stage != "ad":
            problem(
                409, "NOT_RECONCILABLE", "This job is not awaiting ad reconciliation"
            )
        try:
            provider = DeliveryProvider.for_user(db, job.owner_id)
            if hasattr(provider, "configure_budget"):
                provider.configure_budget(engine, job.account_id, "interactive")
            remote = provider.ad_status(data.fb_ad_id)
        except ProviderError:
            problem(502, "FACEBOOK_READ_FAILED", "Could not verify this Facebook ad")
        if str(remote.get("id")) != data.fb_ad_id or not matches_job(job, remote):
            problem(
                409,
                "IDENTITY_MISMATCH",
                "The Facebook account, ad set, creative and launch marker must all match",
            )
        persist_ad(db, job, data.fb_ad_id)
        return job_json(job)


@router.post(
    "/jobs/{job_id}/resolve",
    responses={
        200: {"model": docs.DeliveryJobResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
    },
    description="Admin only. Retry or abandon a needs_reconciliation job stuck at an earlier "
    "stage (before ad creation, with no ad_id recorded). Stage ad still requires /reconcile.",
)
def resolve_early_reconciliation(
    job_id: str,
    data: ResolveEarlyRequest,
    user: User = Depends(require_role("admin")),
):
    with worker_session(engine, "posting") as db:
        if db is None:
            problem(
                409,
                "WORKER_BUSY",
                "A posting operation is in progress; try again shortly",
            )
        job = owned_job(db, user, job_id, lock=True)
        if (
            job.status != "needs_reconciliation"
            or job.stage == "ad"
            or job.results.get("ad_id")
        ):
            problem(
                409,
                "NOT_RESOLVABLE",
                "Only pre-ad needs_reconciliation jobs can be retried or abandoned here",
            )
        now = utcnow()
        if data.action == "abandon":
            job.status = "cancelled"
            job.finished_at = now
            job.retry_allowed = False
            job.failure_id = None
        else:
            job.status = "queued"
            job.available_at = now
            job.finished_at = None
            job.retry_started_at = None
            if job.stage != "video_ready":
                job.stage_started_at = None
            job.write_failures = 0
            job.read_failures = 0
            job.error_code = job.error_message = None
            job.provider_error_code = job.provider_error_subcode = None
            job.retry_allowed = False
            job.failure_id = None
        db.commit()
        return job_json(job)


@router.get(
    "/syncs",
    responses={200: {"model": docs.DeliveryList[docs.DeliverySyncResult]}},
    description="Own buyer/account import schedules; admins see all. Status defaults to "
    "300 seconds for new/pending ads and 3600 for stable ads; performance defaults to "
    "14400 seconds after a successful run. waiting means report processing; deferred means "
    "request capacity is unavailable without consuming retries. "
    "failed stays stopped until an admin restarts it. UI polling does not start an import.",
)
def syncs(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    statement = select(DeliverySync)
    if not user.has_role("admin"):
        statement = statement.where(DeliverySync.owner_id == user.id)
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    records = db.scalars(
        statement.order_by(DeliverySync.account_id, DeliverySync.kind)
        .limit(limit)
        .offset(offset)
    ).all()
    fields = [
        "id",
        "account_id",
        "kind",
        "status",
        "failures",
        "next_run_at",
        "last_success_at",
        "last_reconciled_at",
        "error_message",
    ]
    return page(
        [{field: getattr(record, field) for field in fields} for record in records],
        total,
        limit,
        offset,
    )


@router.post(
    "/syncs/{sync_id}/restart",
    responses={
        200: {"model": docs.DeliverySyncRestartResult},
        **docs.NOT_FOUND,
        **docs.CONFLICT,
    },
    description="Admin or sync owner. No body. Request a refresh/restart. Active, already-due or recently fresh "
    "work returns coalesced=true with its current status. Otherwise reset the failure "
    "counter/deadline and return idle/coalesced=false. Failed report staging is cleared. "
    "Does not synchronously fetch data or enable disabled imports. Repair access first.",
)
def restart_sync(
    sync_id: str,
    user: User = Depends(get_current_active_user),
    lookup: Session = Depends(get_db),
):
    existing = lookup.get(DeliverySync, sync_id)
    if not existing:
        problem(404, "NOT_FOUND", "Import not found")
    if not user.has_role("admin") and existing.owner_id != user.id:
        problem(403, "FORBIDDEN", "Only an administrator or the sync owner can restart this import")
    with worker_session(engine, "sync") as db:
        if db is None:
            return {"id": sync_id, "status": existing.status, "coalesced": True}
        sync = db.get(DeliverySync, sync_id)
        if not sync:
            problem(404, "NOT_FOUND", "Import not found")
        newest_ad = db.scalar(
            select(func.max(ManagedAd.created_at)).where(
                ManagedAd.account_id == sync.account_id,
                ManagedAd.owner_id == sync.owner_id,
            )
        )
        fresh = (
            sync.last_success_at
            and utcnow()
            < sync.last_success_at
            + timedelta(seconds=config.MANUAL_REFRESH_COOLDOWN_SECONDS)
            and (
                not newest_ad
                or newest_ad <= (sync.run_started_at or sync.last_success_at)
            )
        )
        if sync.status in {"waiting", "deferred", "retry_wait", "running"} or (
            sync.status != "failed" and (fresh or sync.next_run_at <= utcnow())
        ):
            return {"id": sync.id, "status": sync.status, "coalesced": True}
        if sync.status == "failed":
            sync.report_state = None
            db.execute(delete(StagedInsight).where(StagedInsight.sync_id == sync.id))
        sync.status, sync.failures, sync.error_message = "idle", 0, None
        sync.run_started_at, sync.next_run_at = None, utcnow()
        db.commit()
        return {"id": sync.id, "status": sync.status, "coalesced": False}


@router.get(
    "/report",
    responses={200: {"model": docs.DeliveryReportResult}},
    description="Own managed-ad daily snapshots; admins see all. Inclusive days window uses "
    "each account's timezone. Decimal amounts and counts are strings. Returns the current "
    "attribution dataset only; keep currencies and action types separate. Reimports replace "
    "snapshots rather than increment totals. days=90 reads retained data, without scheduling "
    "a historical backfill. Recent/correction windows default to 2/35 days and are configurable.",
)
def report(
    days: int = Query(7, ge=1, le=90),
    account_id: Optional[str] = Query(None, max_length=80),
    fb_ad_id: Optional[str] = Query(None, max_length=80),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    account_today = cast(
        func.timezone(
            AdInsight.account_timezone, literal(utcnow(), type_=DateTime(timezone=True))
        ),
        Date,
    )
    statement = (
        select(AdInsight, ManagedAd)
        .join(ManagedAd, AdInsight.managed_ad_id == ManagedAd.id)
        .where(
            AdInsight.report_date.between(account_today - (days - 1), account_today),
            AdInsight.dataset == config.DATASET,
        )
    )
    if not user.has_role("admin"):
        statement = statement.where(ManagedAd.owner_id == user.id)
    if account_id:
        statement = statement.where(
            ManagedAd.account_id == normalize_meta_account_id(account_id)
        )
    if fb_ad_id:
        statement = statement.where(
            ManagedAd.fb_ad_id == validate_numeric_id(fb_ad_id, "fb_ad_id")
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    rows = db.execute(
        statement.order_by(AdInsight.report_date.desc(), ManagedAd.name, AdInsight.id)
        .limit(limit)
        .offset(offset)
    ).all()
    user_ids = {ad.owner_id for _, ad in rows}
    user_ids.update((ad.creative_snapshot or {}).get("created_by_id") for _, ad in rows)
    names = {
        member.id: member.name
        for member in db.scalars(
            select(User).where(
                User.id.in_([identity for identity in user_ids if identity])
            )
        )
    }
    from app.analytics.reporting import extract_meta_funnel_metrics

    data = [
        {
            "id": insight.id,
            "name": ad.name,
            "account_id": ad.account_id,
            "fb_ad_id": ad.fb_ad_id,
            "fb_adset_id": ad.fb_adset_id,
            "launched_by_id": (
                ad.owner_id
                if ad.source_kind != "external_adopted" and ad.job_id is not None
                else None
            ),
            "launched_by_name": (
                names.get(ad.owner_id)
                if ad.source_kind != "external_adopted" and ad.job_id is not None
                else None
            ),
            "creative_created_by_name": names.get(
                (ad.creative_snapshot or {}).get("created_by_id")
            ),
            "creative_asset_id": ad.creative_asset_id,
            "creative_snapshot": ad.creative_snapshot,
            "effective_status": ad.effective_status,
            "report_date": insight.report_date,
            "currency": insight.currency,
            "account_timezone": insight.account_timezone,
            "impressions": str(insight.impressions),
            "clicks": str(insight.clicks),
            "spend": str(insight.spend),
            "actions": insight.actions,
            "action_values": insight.action_values,
            "extra_metrics": insight.extra_metrics,
            **extract_meta_funnel_metrics(insight.actions, insight.extra_metrics),
            "imported_at": insight.imported_at,
        }
        for insight, ad in rows
    ]
    return {**page(data, total, limit, offset), "dataset": config.DATASET}


MAX_SAVED_REPORT_VIEWS = 50


def _report_views_key(user_id: str) -> str:
    return f"user:{user_id}:report_views"


def _load_report_views(db: Session, user_id: str) -> list[dict]:
    pref = db.get(CampaignPreference, _report_views_key(user_id))
    if not pref or not isinstance(pref.settings, dict):
        return []
    views = pref.settings.get("views")
    return [dict(v) for v in views if isinstance(v, dict) and v.get("id")] if isinstance(views, list) else []


def _save_report_views(db: Session, user_id: str, views: list[dict]) -> None:
    key = _report_views_key(user_id)
    now_ts = utcnow()
    payload = {"views": views}
    db.execute(
        pg_insert(CampaignPreference)
        .values(id=key, settings=payload, updated_at=now_ts)
        .on_conflict_do_update(
            index_elements=["id"],
            set_={"settings": payload, "updated_at": now_ts},
        )
    )
    db.commit()


@router.get(
    "/report-views",
    responses={200: {"model": docs.DeliveryReportViewsResult}},
    description="Any active user. List the current user's saved reporting column views and optional default view ID.",
)
def list_report_views(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    views = _load_report_views(db, user.id)
    default_id = next((v["id"] for v in views if v.get("is_default")), None)
    return {"views": views, "default_view_id": default_id}


@router.post(
    "/report-views",
    responses={200: {"model": docs.DeliveryReportViewResult}, **docs.CONFLICT},
    description="Any active user with platform:write. Save a named reporting view (columns, date range, grouping, sort, filters). Setting is_default clears previous defaults for this user. Max 50 views per user.",
)
def create_report_view(
    payload: ReportViewPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    views = _load_report_views(db, user.id)
    if len(views) >= MAX_SAVED_REPORT_VIEWS:
        problem(
            409,
            "VIEW_LIMIT_REACHED",
            f"You can save up to {MAX_SAVED_REPORT_VIEWS} reporting views. Delete an existing view first.",
        )
    if payload.is_default:
        for existing in views:
            existing["is_default"] = False
    now_iso = utcnow().isoformat()
    created = {
        "id": str(uuid4()),
        **payload.model_dump(),
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    views.append(created)
    _save_report_views(db, user.id, views)
    return created


@router.put(
    "/report-views/{view_id}",
    responses={200: {"model": docs.DeliveryReportViewResult}, **docs.NOT_FOUND},
    description="Any active user with platform:write. Update an existing saved reporting view owned by the current user.",
)
def update_report_view(
    view_id: str,
    payload: ReportViewPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    views = _load_report_views(db, user.id)
    target = next((item for item in views if item["id"] == view_id), None)
    if target is None:
        problem(404, "NOT_FOUND", "Reporting view not found")
    if payload.is_default:
        for existing in views:
            existing["is_default"] = False
    target.update(payload.model_dump())
    target["updated_at"] = utcnow().isoformat()
    _save_report_views(db, user.id, views)
    return target


@router.delete(
    "/report-views/{view_id}",
    responses={200: {"model": docs.DeliveryReportViewDeleteResult}, **docs.NOT_FOUND},
    description="Any active user with platform:write. Delete a saved reporting view owned by the current user.",
)
def delete_report_view(
    view_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    views = _load_report_views(db, user.id)
    remaining = [item for item in views if item["id"] != view_id]
    if len(remaining) == len(views):
        problem(404, "NOT_FOUND", "Reporting view not found")
    _save_report_views(db, user.id, remaining)
    return {"id": view_id, "deleted": True}


def _meta_provider(db: Session, user: User, account_id: str) -> DeliveryProvider:
    try:
        provider = DeliveryProvider.for_user(db, user.id)
    except ProviderError as exc:
        problem(502, "FACEBOOK_READ_FAILED", str(exc))
    if hasattr(provider, "configure_budget"):
        provider.configure_budget(engine, account_id, "interactive")
    return provider


META_STATUS_READ_FIELDS = {
    "ad": "id,account_id,status,effective_status,adset_id,creative{id}",
    "adset": "id,account_id,status,effective_status,optimization_goal",
    "campaign": "id,account_id,status,effective_status,objective",
}

META_BUDGET_READ_FIELDS = {
    "adset": "id,account_id,daily_budget,lifetime_budget,optimization_goal",
    "campaign": "id,account_id,daily_budget,lifetime_budget,objective",
}


def _mutate_meta_status(
    db: Session,
    user: User,
    object_type: str,
    raw_object_id: str,
    data: MetaStatusMutationRequest,
) -> dict:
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

    provider = _meta_provider(db, user, account)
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

    now_ts = utcnow()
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
            select(ManagedAd).where(
                ManagedAd.account_id == account,
                ManagedAd.fb_ad_id == object_id,
            )
        )
        if managed is not None:
            managed.effective_status = observed_effective
            managed.status_synced_at = now_ts if observed_effective is not None else None
            if observed_effective is None:
                status_sync = db.scalar(
                    select(DeliverySync).where(
                        DeliverySync.owner_id == (managed.owner_id or user.id),
                        DeliverySync.account_id == account,
                        DeliverySync.kind == "status",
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
    user: User,
    object_type: str,
    raw_object_id: str,
    data: MetaBudgetMutationRequest,
) -> dict:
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

    provider = _meta_provider(db, user, account)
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

    now_ts = utcnow()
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


@router.post(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    return _mutate_meta_status(db, user, "ad", fb_ad_id, data)


@router.post(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    return _mutate_meta_status(db, user, "adset", fb_adset_id, data)


@router.post(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    return _mutate_meta_status(db, user, "campaign", fb_campaign_id, data)


@router.patch(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    return _mutate_meta_budget(db, user, "adset", fb_adset_id, data)


@router.patch(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    return _mutate_meta_budget(db, user, "campaign", fb_campaign_id, data)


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


ADOPTION_BACKFILL_DAYS = 35


def _is_perf_sync_active(db: Session, owner_id: str, account_id: str) -> bool:
    now_ts = utcnow()
    perf_sync = db.scalar(
        select(DeliverySync).where(
            DeliverySync.owner_id == owner_id,
            DeliverySync.account_id == account_id,
            DeliverySync.kind == "performance",
        )
    )
    if perf_sync is None:
        return False
    return perf_sync.status in {"waiting", "deferred", "retry_wait", "running"} or (
        perf_sync.status == "idle" and perf_sync.next_run_at <= now_ts
    )


def _ensure_delivery_syncs(db: Session, owner_id: str, account_id: str) -> bool:
    """Schedule a guaranteed 35-day backfill for a newly adopted ad without bypassing failed-sync limits."""
    now_ts = utcnow()
    target_since = now_ts.date() - timedelta(days=ADOPTION_BACKFILL_DAYS - 1)
    for kind in ["status", "performance"]:
        values = dict(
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
            .on_conflict_do_nothing(index_elements=["owner_id", "account_id", "kind"])
        )
    perf_sync = db.scalar(
        select(DeliverySync).where(
            DeliverySync.owner_id == owner_id,
            DeliverySync.account_id == account_id,
            DeliverySync.kind == "performance",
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


@router.post(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    from app.analytics.models import AnalyticsAudit
    from app.creatives.models import CreativeAsset
    from app.creatives.service import event as creative_event, lock_asset, snapshot

    account = normalize_meta_account_id(data.account_id)
    provider = _meta_provider(db, user, account)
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

    # Consistent lock order: always lock ManagedAd target BEFORE CreativeAsset.
    lock_adoption_target(db, account, data.fb_ad_id)
    existing = db.scalar(
        select(ManagedAd)
        .where(ManagedAd.account_id == account, ManagedAd.fb_ad_id == data.fb_ad_id)
        .with_for_update()
    )
    if existing is not None:
        if not user.has_role("admin") and existing.owner_id != user.id:
            problem(404, "NOT_FOUND", "Managed ad not found")
        coalesced = _is_perf_sync_active(db, existing.owner_id or user.id, account)
        return _managed_ad_json(existing, adopted=False, sync_coalesced=coalesced)

    asset = None
    frozen_snapshot = None
    if data.creative_asset_id:
        lock_asset(db, data.creative_asset_id)
        asset = db.get(CreativeAsset, data.creative_asset_id)
        if not asset or asset.archived_at or asset.analysis_status != "ready":
            problem(
                422,
                "CREATIVE_NOT_READY",
                "Select an analyzed, active library creative",
            )
        frozen_snapshot = snapshot(asset)

    now_ts = utcnow()
    managed = ManagedAd(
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
            select(ManagedAd).where(
                ManagedAd.account_id == account, ManagedAd.fb_ad_id == data.fb_ad_id
            )
        )
        if existing is None or (
            not user.has_role("admin") and existing.owner_id != user.id
        ):
            problem(404, "NOT_FOUND", "Managed ad not found")
        coalesced = _is_perf_sync_active(db, existing.owner_id or user.id, account)
        return _managed_ad_json(existing, adopted=False, sync_coalesced=coalesced)

    coalesced = _ensure_delivery_syncs(db, user.id, account)
    db.add(
        AnalyticsAudit(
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
        creative_event(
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
        )
    db.commit()
    return _managed_ad_json(managed, adopted=True, sync_coalesced=coalesced)


@router.put(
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
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    from app.analytics.models import AnalyticsAudit
    from app.creatives.models import CreativeAsset
    from app.creatives.service import event as creative_event, lock_asset, snapshot

    managed = db.scalar(
        select(ManagedAd).where(ManagedAd.id == managed_ad_id).with_for_update()
    )
    if managed is None or (not user.has_role("admin") and managed.owner_id != user.id):
        problem(404, "NOT_FOUND", "Managed ad not found")
    if managed.binding_revision != data.expected_revision:
        problem(409, "REVISION_CONFLICT", "This link changed; reload before editing")

    before = managed.creative_snapshot
    old_asset_id = managed.creative_asset_id
    asset = None
    if data.creative_asset_id:
        lock_asset(db, data.creative_asset_id)
        asset = db.get(CreativeAsset, data.creative_asset_id)
        if not asset or asset.archived_at or asset.analysis_status != "ready":
            problem(
                422,
                "CREATIVE_NOT_READY",
                "Select an analyzed, active library creative",
            )

    now_ts = utcnow()
    managed.creative_asset_id = asset.id if asset else None
    managed.creative_snapshot = snapshot(asset) if asset else None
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
            actor_id=user.id,
            subject_id=managed.id,
            action="creative_linked",
            details=details,
        )
    )
    target = asset or (db.get(CreativeAsset, old_asset_id) if old_asset_id else None)
    if target is not None:
        creative_event(
            db,
            target,
            user.id,
            "performance_linked",
            {"managed_ad_id": managed.id, **details},
        )
    db.commit()
    return _managed_ad_json(managed)
