"""Idempotency, account authorization, budget guardrails, and audit helpers for ad mutations."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
import hashlib
import json
import re
import time
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.delivery.models import DeliveryMutation
from app.delivery.queue import utcnow
from app.models import MetaAdsConnection, User

NUMERIC_ID_RE = re.compile(r"^[0-9]{1,32}$")
UNSIGNED_INT_RE = re.compile(r"^[0-9]{1,20}$")
MAX_PG_BIGINT = 9_223_372_036_854_775_807


def mutation_problem(
    status: int, code: str, message: str, details: Optional[dict[str, Any]] = None
):
    from fastapi import HTTPException

    raise HTTPException(
        status,
        detail={"error": {"code": code, "message": message, "details": details}},
    )


def validate_numeric_id(value: str, label: str = "object ID") -> str:
    cleaned = (value or "").strip()
    if not NUMERIC_ID_RE.fullmatch(cleaned):
        mutation_problem(
            422, "VALIDATION_ERROR", f"Invalid {label}: expected numeric ID"
        )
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


def _session_dialect_name(db: Session) -> Optional[str]:
    bind = getattr(db, "bind", None)
    if bind is None and hasattr(db, "get_bind"):
        try:
            bind = db.get_bind()
        except Exception:
            bind = None
    return getattr(getattr(bind, "dialect", None), "name", None)


def _session_engine(db: Session):
    if _session_dialect_name(db) != "postgresql":
        return None
    bind = getattr(db, "bind", None)
    if bind is None and hasattr(db, "get_bind"):
        try:
            bind = db.get_bind()
        except Exception:
            return None
    if bind is None:
        return None
    return getattr(bind, "engine", bind)


@contextmanager
def isolated_db_session(db: Session):
    """Open a separate short-lived session on the same Postgres engine without committing `db`."""
    from app.slices.rls import (
        activate_system_rls,
        activate_workspace_rls,
        clear_rls_context,
    )

    eng = _session_engine(db)
    if eng is None:
        yield None
        return
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    session = factory()
    try:
        info = getattr(db, "info", None) or {}
        mode = info.get("_adstudio_rls_mode")
        if mode == "workspace" and info.get("_adstudio_rls_workspace_id"):
            activate_workspace_rls(session, info["_adstudio_rls_workspace_id"])
        elif mode == "system":
            activate_system_rls(session)
        yield session
    finally:
        try:
            clear_rls_context(session)
        finally:
            session.close()


def lock_mutation_key(db: Session, owner_id: str, request_key: str) -> None:
    if _session_dialect_name(db) == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 195558007))"),
            {"key": f"mutation:{owner_id}:{request_key}"},
        )


def lock_mutation_object(
    db: Session,
    platform: str,
    account_id: str,
    object_type: str,
    object_id: str,
) -> None:
    if _session_dialect_name(db) == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 195558009))"),
            {"key": f"budget:{platform}:{account_id}:{object_type}:{object_id}"},
        )


def lock_adoption_target(db: Session, account_id: str, fb_ad_id: str) -> None:
    if _session_dialect_name(db) == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 195558011))"),
            {"key": f"adopt:{account_id}:{fb_ad_id}"},
        )


async def _try_advisory_lock_async(
    db: Session, key: str, salt: int, timeout_seconds: float = 15.0
) -> None:
    if _session_dialect_name(db) != "postgresql":
        return
    deadline = time.monotonic() + timeout_seconds
    while True:
        acquired = db.scalar(
            text(f"SELECT pg_try_advisory_xact_lock(hashtextextended(:key, {salt}))"),
            {"key": key},
        )
        if acquired:
            return
        if time.monotonic() >= deadline:
            mutation_problem(
                409,
                "MUTATION_IN_PROGRESS",
                "Another mutation for this request or resource is currently in progress; retry shortly",
            )
        await asyncio.sleep(0.02)


async def lock_mutation_key_async(
    db: Session, owner_id: str, request_key: str
) -> None:
    await _try_advisory_lock_async(
        db, f"mutation:{owner_id}:{request_key}", 195558007
    )


async def lock_mutation_object_async(
    db: Session,
    platform: str,
    account_id: str,
    object_type: str,
    object_id: str,
) -> None:
    await _try_advisory_lock_async(
        db, f"budget:{platform}:{account_id}:{object_type}:{object_id}", 195558009
    )


def _interpret_existing_mutation(
    existing: Optional[DeliveryMutation], fingerprint: str
) -> Optional[dict[str, Any]]:
    if existing is None:
        return None
    if existing.request_hash != fingerprint:
        mutation_problem(
            409,
            "SUBMISSION_CONFLICT",
            "This request key was already used with different input",
        )
    status = getattr(existing, "status", "confirmed") or "confirmed"
    if status == "pending":
        mutation_problem(
            409,
            "MUTATION_IN_PROGRESS",
            "A mutation with this request key is currently in progress",
        )
    if status == "uncertain":
        mutation_problem(
            409,
            "MUTATION_OUTCOME_UNKNOWN",
            "A previous write with this request key had an uncertain outcome; inspect the provider before retrying with a new request_key",
        )
    return {**(existing.response_payload or {}), "replayed": True}


def lookup_replayed_mutation(
    db: Session,
    owner_id: str,
    request_key: str,
    fingerprint: str,
) -> Optional[dict[str, Any]]:
    existing = db.scalar(
        select(DeliveryMutation).where(
            DeliveryMutation.owner_id == owner_id,
            DeliveryMutation.request_key == request_key,
        )
    )
    return _interpret_existing_mutation(existing, fingerprint)


def find_replayed_mutation(
    db: Session,
    owner_id: str,
    request_key: str,
    fingerprint: str,
) -> Optional[dict[str, Any]]:
    lock_mutation_key(db, owner_id, request_key)
    return lookup_replayed_mutation(db, owner_id, request_key, fingerprint)


async def find_replayed_mutation_async(
    db: Session,
    owner_id: str,
    request_key: str,
    fingerprint: str,
) -> Optional[dict[str, Any]]:
    await lock_mutation_key_async(db, owner_id, request_key)
    return lookup_replayed_mutation(db, owner_id, request_key, fingerprint)


class MutationIntent:
    """Tracks a durable pre-write DeliveryMutation intent record."""

    def __init__(
        self,
        intent_id: str,
        *,
        isolated: bool,
        fallback_row: Optional[DeliveryMutation] = None,
    ):
        self.id = intent_id
        self.isolated = isolated
        self.fallback_row = fallback_row


def begin_mutation_intent(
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
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    previous_budget_minor: Optional[int] = None,
    new_budget_minor: Optional[int] = None,
    workspace_id: Optional[str] = None,
) -> MutationIntent:
    """Persist a durable status='pending' mutation intent BEFORE dispatching the provider write."""
    info = getattr(db, "info", None) or {}
    resolved_ws = workspace_id or info.get("_adstudio_rls_workspace_id") or "default"
    intent_id = str(uuid4())
    row = DeliveryMutation(
        workspace_id=resolved_ws,
        id=intent_id,
        platform=platform,
        owner_id=owner_id,
        actor_id=actor_id,
        account_id=account_id,
        object_type=object_type,
        object_id=object_id,
        action=action,
        status="pending",
        request_key=request_key,
        request_hash=request_hash,
        previous_status=previous_status,
        new_status=new_status,
        previous_budget_minor=previous_budget_minor,
        new_budget_minor=new_budget_minor,
        reason=reason,
        response_payload={},
        created_at=utcnow(),
    )
    with isolated_db_session(db) as iso:
        if iso is not None:
            iso.add(row)
            try:
                iso.commit()
            except IntegrityError:
                iso.rollback()
                existing = lookup_replayed_mutation(
                    db, owner_id, request_key, request_hash
                )
                if existing is not None:
                    mutation_problem(
                        409,
                        "MUTATION_IN_PROGRESS",
                        "A mutation with this request key already exists",
                    )
                mutation_problem(
                    409,
                    "SUBMISSION_CONFLICT",
                    "This request key was already used",
                )
            return MutationIntent(intent_id, isolated=True)
    db.add(row)
    return MutationIntent(intent_id, isolated=False, fallback_row=row)


def abort_mutation_intent(db: Session, intent: Optional[MutationIntent]) -> None:
    """Remove a pending intent after a confirmed pre-write provider rejection."""
    if intent is None:
        return
    if intent.isolated:
        with isolated_db_session(db) as iso:
            if iso is not None:
                row = iso.get(DeliveryMutation, intent.id)
                if row is not None and row.status == "pending":
                    iso.delete(row)
                    iso.commit()
    elif intent.fallback_row is not None:
        if hasattr(db, "added") and intent.fallback_row in db.added:
            db.added.remove(intent.fallback_row)
        elif hasattr(db, "expunge"):
            try:
                db.expunge(intent.fallback_row)
            except Exception:
                pass


def mark_mutation_uncertain(db: Session, intent: Optional[MutationIntent]) -> None:
    """Durably mark a mutation intent as 'uncertain' after an ambiguous write or commit failure."""
    if intent is None:
        return
    if intent.isolated:
        with isolated_db_session(db) as iso:
            if iso is not None:
                row = iso.get(DeliveryMutation, intent.id)
                if row is not None and row.status != "confirmed":
                    row.status = "uncertain"
                    iso.commit()
    elif intent.fallback_row is not None:
        intent.fallback_row.status = "uncertain"
        try:
            db.commit()
        except Exception:
            pass


def confirm_mutation_intent(
    db: Session,
    intent: MutationIntent,
    *,
    response_payload: dict[str, Any],
    new_status: Optional[str] = None,
    new_budget_minor: Optional[int] = None,
) -> Optional[DeliveryMutation]:
    """Attach the confirmed response to the pending intent inside the caller's transaction."""
    if intent.isolated:
        row = db.get(DeliveryMutation, intent.id)
        if row is not None:
            row.status = "confirmed"
            row.response_payload = response_payload
            if new_status is not None:
                row.new_status = new_status
            if new_budget_minor is not None:
                row.new_budget_minor = new_budget_minor
        return row
    if intent.fallback_row is not None:
        intent.fallback_row.status = "confirmed"
        intent.fallback_row.response_payload = response_payload
        if new_status is not None:
            intent.fallback_row.new_status = new_status
        if new_budget_minor is not None:
            intent.fallback_row.new_budget_minor = new_budget_minor
        return intent.fallback_row
    return None


def commit_confirmed_mutation(
    db: Session,
    intent: MutationIntent,
    *,
    write_unknown_code: str,
    owner_id: str,
    request_key: str,
    fingerprint: str,
) -> Optional[dict[str, Any]]:
    """Commit the confirmed mutation atomically; mark uncertain if post-write DB commit fails."""
    try:
        db.commit()
        return None
    except IntegrityError:
        db.rollback()
        replayed = lookup_replayed_mutation(db, owner_id, request_key, fingerprint)
        if replayed is not None:
            return replayed
        mark_mutation_uncertain(db, intent)
        mutation_problem(
            502,
            write_unknown_code,
            "Provider write completed, but recording the local receipt failed; inspect the provider before retrying with a new request_key",
        )
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        mark_mutation_uncertain(db, intent)
        mutation_problem(
            502,
            write_unknown_code,
            "Provider write completed, but recording the local receipt failed; inspect the provider before retrying with a new request_key",
        )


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
    workspace_id: Optional[str] = None,
) -> DeliveryMutation:
    info = getattr(db, "info", None) or {}
    resolved_ws = workspace_id or info.get("_adstudio_rls_workspace_id") or "default"
    row = DeliveryMutation(
        workspace_id=resolved_ws,
        platform=platform,
        owner_id=owner_id,
        actor_id=actor_id,
        account_id=account_id,
        object_type=object_type,
        object_id=object_id,
        action=action,
        status="confirmed",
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
    max_daily_budget_minor: Optional[int] = None,
) -> None:
    if (
        max_daily_budget_minor is not None
        and max_daily_budget_minor > 0
        and new_budget_minor > max_daily_budget_minor
    ):
        mutation_problem(
            422,
            "BUDGET_EXCEEDS_CEILING",
            f"Daily budget ({new_budget_minor}) exceeds server maximum ({max_daily_budget_minor})",
        )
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
    if isinstance(value, int):
        return value if 0 <= value <= MAX_PG_BIGINT else None
    text_val = str(value).strip()
    if not UNSIGNED_INT_RE.fullmatch(text_val):
        return None
    parsed = int(text_val)
    return parsed if parsed <= MAX_PG_BIGINT else None


def parse_strict_minor_int(
    value: Any,
    *,
    label: str,
    required: bool = False,
    error_code: str = "FACEBOOK_READ_FAILED",
) -> Optional[int]:
    """Parse an integer minor-unit amount; raise structured error on malformed data instead of failing open."""
    if value is None or value == "":
        if required:
            mutation_problem(
                422,
                "BUDGET_MODE_UNSUPPORTED",
                f"Target does not expose a daily budget ({label} is absent)",
            )
        return None
    if isinstance(value, bool):
        mutation_problem(502, error_code, f"Provider returned malformed {label}")
    if isinstance(value, int):
        if 0 <= value <= MAX_PG_BIGINT:
            return value
        mutation_problem(502, error_code, f"Provider returned out-of-range {label}")
    text_val = str(value).strip()
    if not UNSIGNED_INT_RE.fullmatch(text_val):
        mutation_problem(502, error_code, f"Provider returned malformed {label}")
    parsed = int(text_val)
    if parsed > MAX_PG_BIGINT:
        mutation_problem(502, error_code, f"Provider returned out-of-range {label}")
    return parsed


def verify_meta_account_access(
    db: Session,
    user: User,
    account_id: str,
    provider: Any,
) -> str:
    normalized = normalize_meta_account_id(account_id)
    user_id = getattr(user, "id", None)
    if isinstance(db, Session) and isinstance(user_id, str) and user_id:
        owned_rows = db.scalars(
            select(MetaAdsConnection).where(MetaAdsConnection.user_id == user_id)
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
    if isinstance(provider_account, str) and provider_account.strip():
        cleaned_account = provider_account.strip()
        pinned = (
            cleaned_account
            if cleaned_account.startswith("act_")
            else f"act_{cleaned_account}"
        )
        if normalized != pinned:
            mutation_problem(
                404, "NOT_FOUND", "Meta ad account not found or inaccessible"
            )
        return normalized

    if provider is not None and callable(getattr(provider, "get_ad_accounts", None)):
        from app.services.facebook_service import FacebookService

        if isinstance(provider, FacebookService):
            token = getattr(provider, "access_token", None)
            if not (isinstance(token, str) and token.strip()):
                return normalized
        try:
            accounts = provider.get_ad_accounts()
        except Exception:
            mutation_problem(
                502,
                "FACEBOOK_READ_FAILED",
                "Could not verify Meta ad account access",
            )
        if isinstance(accounts, (list, tuple, set)):
            accessible_ids = {
                str(item.get("id"))
                if str(item.get("id", "")).startswith("act_")
                else f"act_{item.get('id')}"
                for item in accounts
                if isinstance(item, dict) and item.get("id")
            }
            if normalized not in accessible_ids:
                mutation_problem(
                    404, "NOT_FOUND", "Meta ad account not found or inaccessible"
                )
    return normalized


def verify_meta_account_access_for_enqueue(
    db: Session,
    user: User,
    account_id: str,
) -> str:
    """Enforce Meta ad account ownership/pinning at enqueue time without requiring live Meta Graph calls."""
    normalized = normalize_meta_account_id(account_id)
    user_id = getattr(user, "id", None)
    if not (isinstance(db, Session) and isinstance(user_id, str) and user_id):
        return normalized

    owned_rows = db.scalars(
        select(MetaAdsConnection).where(MetaAdsConnection.user_id == user_id)
    ).all()
    if any(row.is_active for row in owned_rows):
        return verify_meta_account_access(db, user, normalized, provider=None)

    from app.services.meta_connection import resolve_meta_connection

    public, _token = resolve_meta_connection(db, user_id)
    pinned = public.get("ad_account_id") if isinstance(public, dict) else None
    if public.get("connected") and isinstance(pinned, str) and pinned.strip():
        if normalized != normalize_meta_account_id(pinned):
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


def verify_meta_object_type(remote: dict[str, Any], expected_type: str) -> None:
    """Verify the Meta Graph node type matches the requested typed endpoint (ad, adset, campaign)."""
    expected = expected_type.lower()
    metadata = remote.get("metadata")
    if isinstance(metadata, dict) and metadata.get("type"):
        actual = str(metadata["type"]).strip().lower()
        if actual != expected:
            mutation_problem(
                404,
                "NOT_FOUND",
                f"Meta {expected} not found in this ad account",
            )
        return

    # Fallback when Graph metadata is omitted (e.g. unit stubs): require type-exclusive fields
    # and reject fields exclusive to other node types.
    if expected == "ad":
        if "objective" in remote or "optimization_goal" in remote:
            mutation_problem(404, "NOT_FOUND", "Meta ad not found in this ad account")
        if not (remote.get("adset_id") or remote.get("creative")):
            mutation_problem(404, "NOT_FOUND", "Meta ad not found in this ad account")
    elif expected == "adset":
        if "objective" in remote or "creative" in remote or "adset_id" in remote:
            mutation_problem(
                404, "NOT_FOUND", "Meta adset not found in this ad account"
            )
        if not (
            remote.get("optimization_goal")
            or remote.get("billing_event")
            or remote.get("campaign_id")
        ):
            mutation_problem(
                404, "NOT_FOUND", "Meta adset not found in this ad account"
            )
    elif expected == "campaign":
        if (
            "optimization_goal" in remote
            or "creative" in remote
            or "adset_id" in remote
        ):
            mutation_problem(
                404, "NOT_FOUND", "Meta campaign not found in this ad account"
            )
        if not (
            remote.get("objective")
            or remote.get("buying_type")
            or remote.get("special_ad_categories") is not None
        ):
            mutation_problem(
                404, "NOT_FOUND", "Meta campaign not found in this ad account"
            )
