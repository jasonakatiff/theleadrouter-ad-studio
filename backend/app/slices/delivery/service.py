"""Workspace-scoped delivery queue, persistence, cancellation, and retry services."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any, Callable

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.delivery import config
from app.delivery.queue import get_settings, utcnow
from app.slices.workspace_scope import require_workspace_id, with_workspace
from .models import (
    DeliveryJob,
    DeliveryNotification,
    DeliveryPostAttempt,
    DeliverySync,
    FacebookAd,
    ManagedAd,
)
from .state_machine import (
    InvalidDeliveryTransitionError,
    transition_delivery_job,
    validate_delivery_job_transition,
)


def visible_workspace_jobs(workspace_id: str, user: Any):
    """Build a workspace-scoped Select for DeliveryJob visible to user."""
    statement = with_workspace(select(DeliveryJob), workspace_id, DeliveryJob)
    return (
        statement
        if user.has_role("admin")
        else statement.where(DeliveryJob.owner_id == user.id)
    )


def visible_workspace_notifications(workspace_id: str, user: Any):
    """Build a workspace-scoped Select for unread unresolved failure notifications."""
    statement = with_workspace(
        select(DeliveryNotification)
        .join(DeliveryJob)
        .where(
            DeliveryNotification.user_id == user.id,
            DeliveryNotification.failure_id == DeliveryJob.failure_id,
            DeliveryJob.status.in_(["failed", "needs_reconciliation"]),
        ),
        workspace_id,
        DeliveryNotification,
        DeliveryJob,
    )
    return (
        statement
        if user.has_role("admin")
        else statement.where(DeliveryJob.owner_id == user.id)
    )


def enqueue_delivery_job(
    db: Session,
    workspace_id: str,
    owner_id: str,
    request_key: str,
    account_id: str,
    kind: str,
    payload: dict[str, Any],
) -> DeliveryJob:
    """Idempotently enqueue a workspace-scoped DeliveryJob under per-buyer advisory lock."""
    resolved_ws = require_workspace_id(workspace_id)
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                account_id,
                kind,
                {
                    key: value
                    for key, value in payload.items()
                    if key != "creative_snapshot"
                },
            ],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()

    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:owner, 195558003))"),
        {"owner": owner_id},
    )
    existing = db.scalar(
        with_workspace(
            select(DeliveryJob).where(
                DeliveryJob.owner_id == owner_id,
                DeliveryJob.request_key == request_key,
            ),
            resolved_ws,
            DeliveryJob,
        )
    )
    if existing:
        if existing.request_hash != fingerprint:
            raise ValueError("This request key was already used with different input")
        db.commit()
        return existing

    pending_stmt = with_workspace(
        select(func.count())
        .select_from(DeliveryJob)
        .where(
            DeliveryJob.owner_id == owner_id,
            DeliveryJob.status.in_(["queued", "working"]),
        ),
        resolved_ws,
        DeliveryJob,
    )
    pending = db.scalar(pending_stmt) or 0
    if pending >= config.MAX_PENDING_PER_BUYER:
        raise ValueError("Your posting queue is full")

    job = DeliveryJob(
        workspace_id=resolved_ws,
        owner_id=owner_id,
        request_key=request_key,
        request_hash=fingerprint,
        account_id=account_id,
        kind=kind,
        name=payload["name"],
        payload=payload,
        results=(
            {"creative_id": payload["resume_creative_id"]}
            if payload.get("resume_creative_id")
            else {}
        ),
        generated_ad_id=payload.get("generated_ad_id"),
        creative_asset_id=payload.get("creative_asset_id"),
        creative_snapshot=payload.get("creative_snapshot"),
        stage=(
            ("video_upload" if payload.get("media_type") == "video" else "image")
            if kind == "launch" and not payload.get("resume_creative_id")
            else "ad"
        ),
    )
    db.add(job)
    db.flush()

    if job.creative_asset_id:
        from app.slices.creative_studio import CreativeAsset, record_creative_event

        asset = db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == job.creative_asset_id),
                resolved_ws,
                CreativeAsset,
            )
        )
        if asset is not None:
            record_creative_event(
                db,
                asset,
                owner_id,
                "launched",
                {
                    "job_id": job.id,
                    "metadata_revision": job.creative_snapshot["metadata_revision"],
                },
                workspace_id=resolved_ws,
            )

    get_settings(db)
    db.commit()
    return job


def persist_workspace_ad(
    db: Session,
    job: DeliveryJob,
    fb_ad_id: str,
    now_fn: Callable[[], datetime] = utcnow,
) -> DeliveryJob:
    """Persist local FacebookAd, ManagedAd, and DeliverySync rows on confirmed ad creation."""
    resolved_ws = require_workspace_id(job.workspace_id)
    validate_delivery_job_transition(str(job.status), "succeeded")
    p, result = job.payload, job.results
    creative_id = result.get("creative_id") or p["creative_id"]
    adset_id = p["adset_id"]
    local_id = None

    if job.kind == "launch":
        local_id = job.id
        existing_ad = db.scalar(
            with_workspace(
                select(FacebookAd).where(FacebookAd.id == local_id),
                resolved_ws,
                FacebookAd,
            )
        )
        if not existing_ad:
            db.add(
                FacebookAd(
                    workspace_id=resolved_ws,
                    id=local_id,
                    created_by_id=job.owner_id,
                    adset_id=p["local_adset_id"],
                    name=job.name,
                    creative_name=job.name,
                    media_type=p["media_type"],
                    image_url=p["media_url"] if p["media_type"] == "image" else None,
                    video_url=p["media_url"] if p["media_type"] == "video" else None,
                    video_id=result.get("video_id"),
                    thumbnail_url=p.get("thumbnail_url") or result.get("thumbnail_url"),
                    bodies=[p["primary_text"]],
                    headlines=[p["headline"]],
                    description=p.get("description"),
                    cta=p["cta"],
                    website_url=p["website_url"],
                    status=p["status"],
                    fb_ad_id=fb_ad_id,
                    fb_creative_id=creative_id,
                )
            )
            db.flush()

    db.execute(
        insert(ManagedAd)
        .values(
            workspace_id=resolved_ws,
            job_id=job.id,
            owner_id=job.owner_id,
            creative_asset_id=job.creative_asset_id,
            creative_snapshot=job.creative_snapshot,
            account_id=job.account_id,
            fb_ad_id=fb_ad_id,
            fb_adset_id=adset_id,
            fb_creative_id=creative_id,
            local_ad_id=local_id,
            generated_ad_id=job.generated_ad_id,
            name=job.name,
            effective_status=None,
        )
        .on_conflict_do_nothing(index_elements=["job_id"])
    )
    for sync_kind in ("status", "performance"):
        db.execute(
            insert(DeliverySync)
            .values(
                workspace_id=resolved_ws,
                owner_id=job.owner_id,
                account_id=job.account_id,
                kind=sync_kind,
            )
            .on_conflict_do_nothing(constraint="uq_delivery_sync")
        )

    job.results = {**result, "ad_id": fb_ad_id}
    transition_delivery_job(job, "succeeded")
    job.stage = "complete"
    job.error_message = None
    job.finished_at = now_fn()
    job.error_code = None
    job.provider_error_code = None
    job.provider_error_subcode = None
    job.retry_allowed = False

    db.execute(
        with_workspace(
            update(DeliveryPostAttempt)
            .where(
                DeliveryPostAttempt.job_id == job.id,
                DeliveryPostAttempt.finished_at.is_(None),
            )
            .values(finished_at=now_fn()),
            resolved_ws,
            DeliveryPostAttempt,
        )
    )
    db.commit()
    return job


def cancel_delivery_job(
    db: Session,
    job: DeliveryJob,
    now_fn: Callable[[], datetime] = utcnow,
) -> DeliveryJob:
    """Cancel a queued job using the delivery state machine."""
    transition_delivery_job(job, "cancelled")
    job.finished_at = now_fn()
    db.commit()
    return job


def retry_delivery_job(
    db: Session,
    job: DeliveryJob,
    failure_id: str,
    now_fn: Callable[[], datetime] = utcnow,
) -> DeliveryJob:
    """Validate and requeue a failed delivery job."""
    if (
        not job.retry_allowed
        or not job.failure_id
        or job.failure_id != failure_id
        or job.results.get("ad_id")
    ):
        raise ValueError(
            "This failure cannot be retried. Refresh the job and reconcile any uncertain result."
        )
    try:
        transition_delivery_job(job, "queued")
    except InvalidDeliveryTransitionError as exc:
        raise ValueError(
            "This failure cannot be retried. Refresh the job and reconcile any uncertain result."
        ) from exc

    job.available_at = now_fn()
    job.finished_at = None
    job.retry_started_at = None
    if job.stage != "video_ready":
        job.stage_started_at = None
    job.write_failures = 0
    job.read_failures = 0
    job.error_code = None
    job.error_message = None
    job.provider_error_code = None
    job.provider_error_subcode = None
    job.retry_allowed = False
    job.failure_id = None
    db.commit()
    return job
