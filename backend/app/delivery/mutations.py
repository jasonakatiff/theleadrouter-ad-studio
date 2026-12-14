"""Idempotency, account authorization, budget guardrails, and audit helpers for ad mutations."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.delivery.models import DeliveryMutation
from app.delivery.queue import utcnow
from app.models import MetaAdsConnection, User

NUMERIC_ID_RE = re.compile(r"^[0-9]{1,32}$")


def mutation_problem(status: int, code: str, message: str):
    from fastapi import HTTPException

    raise HTTPException(
        status,
        detail={"error": {"code": code, "message": message, "details": None}},
    )


def validate_numeric_id(value: str, label: str = "object ID") -> str:
    cleaned = (value or "").strip()
    if not NUMERIC_ID_RE.fullmatch(cleaned):
        mutation_problem(422, "VALIDATION_ERROR", f"Invalid {label}: expected numeric ID")
    return cleaned


def normalize_meta_account_id(value: str) -> str:
    raw = (value or "").strip()
    digits = raw[4:] if raw.startswith("act_") else raw
    if not NUMERIC_ID_RE.fullmatch(digits):
        mutation_problem(
            422, "VALIDATION_ERROR", "Invalid Meta account_id: expected act_<digits>"
        )
    return f"act_{digits}"


def mutation_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lock_mutation_key(db: Session, owner_id: str, request_key: str) -> None:
    bind = getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect_name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 195558007))"),
            {"key": f"mutation:{owner_id}:{request_key}"},
        )


def find_replayed_mutation(
    db: Session,
    owner_id: str,
    request_key: str,
    fingerprint: str,
) -> Optional[dict[str, Any]]:
    lock_mutation_key(db, owner_id, request_key)
    existing = db.scalar(
        select(DeliveryMutation).where(
            DeliveryMutation.owner_id == owner_id,
            DeliveryMutation.request_key == request_key,
        )
    )
    if existing is None:
        return None
    if existing.request_hash != fingerprint:
        mutation_problem(
            409,
            "SUBMISSION_CONFLICT",
            "This request key was already used with different input",
        )
    return {**(existing.response_payload or {}), "replayed": True}


def record_mutation(
    db: Session,
    *,
    platform: str,
    owner_id: str,
    actor_id: str,
    account_id: str,
    object_type: str,
    object_id: str,
    action: str,
    request_key: str,
    request_hash: str,
    reason: str,
    response_payload: dict[str, Any],
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    previous_budget_minor: Optional[int] = None,
    new_budget_minor: Optional[int] = None,
) -> DeliveryMutation:
    row = DeliveryMutation(
        platform=platform,
        owner_id=owner_id,
        actor_id=actor_id,
        account_id=account_id,
        object_type=object_type,
        object_id=object_id,
        action=action,
        request_key=request_key,
        request_hash=request_hash,
        previous_status=previous_status,
        new_status=new_status,
        previous_budget_minor=previous_budget_minor,
        new_budget_minor=new_budget_minor,
        reason=reason,
        response_payload=response_payload,
        created_at=utcnow(),
    )
    db.add(row)
    return row


def validate_budget_guardrails(
    *,
    new_budget_minor: int,
    previous_budget_minor: Optional[int],
    min_daily_budget_minor: Optional[int],
    confirm_large_delta: bool,
) -> None:
    if (
        min_daily_budget_minor is not None
        and min_daily_budget_minor > 0
        and new_budget_minor < min_daily_budget_minor
    ):
        mutation_problem(
            422,
            "BUDGET_BELOW_MINIMUM",
            f"Daily budget ({new_budget_minor}) is below account minimum ({min_daily_budget_minor})",
        )
    if (
        previous_budget_minor is not None
        and previous_budget_minor > 0
        and abs(new_budget_minor - previous_budget_minor) * 2 > previous_budget_minor
        and not confirm_large_delta
    ):
        mutation_problem(
            422,
            "BUDGET_DELTA_EXCEEDS_GUARDRAIL",
            "Budget change exceeds 50% safety guardrail; pass confirm_large_delta=true to proceed",
        )


def parse_optional_minor_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def verify_meta_account_access(
    db: Session,
    user: User,
    account_id: str,
    provider: Any,
) -> str:
    normalized = normalize_meta_account_id(account_id)
    owned_rows = db.scalars(
        select(MetaAdsConnection).where(MetaAdsConnection.user_id == user.id)
    ).all()
    active_personal = next((row for row in owned_rows if row.is_active), None)
    if active_personal is not None:
        owned_ids = {
            row.ad_account_id
            if row.ad_account_id.startswith("act_")
            else f"act_{row.ad_account_id}"
            for row in owned_rows
            if row.ad_account_id
        }
        if normalized not in owned_ids:
            mutation_problem(
                404, "NOT_FOUND", "Meta ad account not found or inaccessible"
            )
        return normalized

    provider_account = getattr(provider, "ad_account_id", None)
    if provider_account:
        pinned = (
            provider_account
            if provider_account.startswith("act_")
            else f"act_{provider_account}"
        )
        if normalized != pinned:
            mutation_problem(
                404, "NOT_FOUND", "Meta ad account not found or inaccessible"
            )
        return normalized

    if hasattr(provider, "get_ad_accounts"):
        try:
            accounts = provider.get_ad_accounts()
        except Exception:
            mutation_problem(
                502,
                "FACEBOOK_READ_FAILED",
                "Could not verify Meta ad account access",
            )
        accessible_ids = {
            str(item.get("id"))
            if str(item.get("id", "")).startswith("act_")
            else f"act_{item.get('id')}"
            for item in (accounts or [])
            if isinstance(item, dict) and item.get("id")
        }
        if normalized not in accessible_ids:
            mutation_problem(
                404, "NOT_FOUND", "Meta ad account not found or inaccessible"
            )
    return normalized


def verify_meta_object_account(remote: dict[str, Any], expected_account_id: str) -> None:
    expected = normalize_meta_account_id(expected_account_id)
    raw = remote.get("account_id")
    if not raw:
        mutation_problem(404, "NOT_FOUND", "Meta object not found in this ad account")
    remote_acc = str(raw).strip()
    if not remote_acc.startswith("act_"):
        remote_acc = f"act_{remote_acc}"
    if remote_acc != expected:
        mutation_problem(404, "NOT_FOUND", "Meta object not found in this ad account")
