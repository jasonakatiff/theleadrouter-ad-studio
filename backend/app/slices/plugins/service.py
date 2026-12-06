"""Workspace-scoped plugin installation, execution, and leased worker service logic."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
import threading

from fastapi import Depends, HTTPException
from sqlalchemy import and_, or_, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core import plugin_config as limits
from app.database import get_db
from app.schemas.plugins import PLACEHOLDER, PluginDocument, bounded_json
from app.slices.platform import User
from app.slices.rls import (
    RLS_SYSTEM_ROLE,
    activate_workspace_rls,
    ensure_rls_foundation,
)
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import trace_context

from .models import PluginInstallation, PluginRun
from .state_machine import (
    PENDING_PLUGIN_RUN_STATES,
    assert_plugin_run_transition,
    can_transition_plugin_run,
    transition_plugin_run,
)

PENDING = PENDING_PLUGIN_RUN_STATES

_RLS_INIT_LOCK = threading.Lock()
_RLS_READY_BINDS: set[int] = set()


def ensure_plugins_rls(db: Session) -> None:
    """Provision PostgreSQL RLS roles and forced policies once per database engine."""
    bind = db.get_bind()
    if getattr(bind.dialect, "name", "") != "postgresql":
        return
    bind_id = id(bind)
    if bind_id in _RLS_READY_BINDS:
        return
    with _RLS_INIT_LOCK:
        if bind_id in _RLS_READY_BINDS:
            return
        if isinstance(bind, Engine):
            with bind.begin() as conn:
                ensure_rls_foundation(conn)
            _RLS_READY_BINDS.add(bind_id)


def plugins_rls_guard(db: Session = Depends(get_db)) -> Iterator[None]:
    """Ensure RLS readiness before route dependencies and clean transaction role state on exit."""
    ensure_plugins_rls(db)
    try:
        yield
    except Exception:
        if db.in_transaction():
            db.rollback()
        raise
    finally:
        if db.in_transaction():
            db.execute(text("RESET ROLE"))
            db.execute(
                text("SELECT set_config('app.current_workspace_id', '', true)")
            )


def now() -> datetime:
    return datetime.now(timezone.utc)


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def pagination(total: int, limit: int, offset: int, length: int) -> dict:
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "hasMore": offset + length < total,
    }


def plugin_payload(row: PluginInstallation) -> dict:
    return {
        "id": row.id,
        "document": row.document,
        "packageDigest": row.package_digest,
        "enabled": row.enabled,
        "configuration": row.configuration,
        "workerKeyPrefix": row.worker_key_prefix,
        "workerKeyExpiresAt": row.worker_key_expires_at,
        "workerLastSeenAt": row.worker_last_seen_at,
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


def run_payload(row: PluginRun, installation: PluginInstallation) -> dict:
    return {
        "id": row.id,
        "pluginId": row.installation_id,
        "pluginName": installation.document["name"],
        "pluginVersion": installation.version,
        "packageDigest": row.package_digest,
        "status": row.status,
        "inputs": row.inputs,
        "configuration": row.configuration,
        "output": row.output,
        "error": row.error,
        "createdAt": row.created_at,
        "completedAt": row.completed_at,
        "expiresAt": row.expires_at,
    }


def owned(
    db: Session,
    workspace_id: str,
    user_id: str,
    plugin_id: object,
    include_archived: bool = False,
) -> PluginInstallation:
    ws_id = require_workspace_id(workspace_id)
    query = with_workspace(
        db.query(PluginInstallation), ws_id, PluginInstallation
    ).filter_by(id=str(plugin_id), user_id=user_id)
    if not include_archived:
        query = query.filter(PluginInstallation.archived_at.is_(None))
    row = query.populate_existing().with_for_update().first()
    if row is None:
        raise HTTPException(404, "Plugin not found")
    return row


def owned_run(
    db: Session,
    workspace_id: str,
    user_id: str,
    run_id: object,
) -> tuple[PluginInstallation, PluginRun]:
    ws_id = require_workspace_id(workspace_id)
    hint = (
        with_workspace(
            db.query(PluginRun.installation_id).join(PluginInstallation),
            ws_id,
            PluginRun,
            PluginInstallation,
        )
        .filter(
            PluginRun.id == str(run_id),
            PluginInstallation.user_id == user_id,
        )
        .first()
    )
    if hint is None:
        raise HTTPException(404, "Run not found")
    installation = owned(
        db, ws_id, user_id, hint.installation_id, include_archived=True
    )
    expire_runs(db, ws_id, installation.id)
    row = (
        with_workspace(db.query(PluginRun), ws_id, PluginRun)
        .filter_by(id=str(run_id))
        .populate_existing()
        .with_for_update()
        .one()
    )
    return installation, row


def expire_runs(db: Session, workspace_id: str, installation_id: str) -> None:
    ws_id = require_workspace_id(workspace_id)
    for src in PENDING:
        assert_plugin_run_transition(src, "expired")
    timestamp = now()
    with_workspace(db.query(PluginRun), ws_id, PluginRun).filter(
        PluginRun.installation_id == installation_id,
        PluginRun.status.in_(PENDING),
        or_(
            PluginRun.expires_at <= timestamp,
            and_(
                PluginRun.status == "running", PluginRun.lease_expires_at <= timestamp
            ),
        ),
    ).update(
        {
            "status": "expired",
            "error": "The service deadline expired. Start a new run to try again.",
            "completed_at": timestamp,
        },
        synchronize_session=False,
    )


def cancel_pending(
    db: Session,
    workspace_id: str,
    row: PluginInstallation,
) -> None:
    ws_id = require_workspace_id(workspace_id)
    for src in PENDING:
        assert_plugin_run_transition(src, "cancelled")
    with_workspace(db.query(PluginRun), ws_id, PluginRun).filter(
        PluginRun.installation_id == row.id, PluginRun.status.in_(PENDING)
    ).update(
        {"status": "cancelled", "completed_at": now()},
        synchronize_session=False,
    )


def bound_values(fields: list, values: dict, require: bool = True) -> dict:
    if set(values) - {field.name for field in fields}:
        raise HTTPException(422, "Inputs contain undeclared fields")
    result = {}
    for field in fields:
        value = values.get(field.name, field.default)
        if require and field.required and (value is None or value == ""):
            raise HTTPException(422, f"{field.label} is required")
        if field.kind != "json" and value is not None and not isinstance(value, str):
            raise HTTPException(422, f"{field.label} requires text")
        result[field.name] = value
    try:
        return bounded_json(result)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def evaluate_template(template: object, values: dict) -> object:
    remaining = limits.MAX_VALUE_BYTES

    def encoded(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def consume(size: int) -> None:
        nonlocal remaining
        remaining -= size
        if remaining < 0:
            raise ValueError("Plugin data exceeds the size limit")

    def render(value: object) -> object:
        if isinstance(value, str):
            match = PLACEHOLDER.fullmatch(value)
            if match:
                result = values[match.group(1)]
                consume(len(encoded(result).encode()))
                return result
            parts: list[str] = []
            consume(2)

            def append(part: str) -> None:
                consume(len(encoded(part).encode()) - 2)
                parts.append(part)

            cursor = 0
            for match in PLACEHOLDER.finditer(value):
                append(value[cursor : match.start()])
                replacement = values[match.group(1)]
                append(
                    replacement
                    if isinstance(replacement, str)
                    else encoded(replacement)
                )
                cursor = match.end()
            append(value[cursor:])
            return "".join(parts)
        if isinstance(value, list):
            consume(2 + max(0, len(value) - 1) * 2)
            return [render(item) for item in value]
        if isinstance(value, dict):
            consume(2 + max(0, len(value) - 1) * 2)
            result_map = {}
            for key, child in value.items():
                consume(len(encoded(key).encode()) + 2)
                result_map[key] = render(child)
            return result_map
        consume(len(encoded(value).encode()))
        return value

    return render(template)


def install(
    db: Session,
    workspace_id: str,
    user: object,
    document: PluginDocument,
) -> tuple[dict, bool]:
    ws_id = require_workspace_id(workspace_id)
    user_id = getattr(user, "id")
    db.query(User).filter_by(id=user_id).with_for_update().one()
    data = document.model_dump(mode="json")
    package_digest = digest(data)
    row = (
        with_workspace(db.query(PluginInstallation), ws_id, PluginInstallation)
        .filter_by(user_id=user_id, slug=document.slug, version=document.version)
        .with_for_update()
        .first()
    )
    if row:
        if row.package_digest != package_digest:
            raise HTTPException(
                409,
                "This version already exists with different content. Use a new version.",
            )
        if row.archived_at is not None:
            row.archived_at = None
            row.enabled = True
            row.updated_at = now()
            db.flush()
            payload = plugin_payload(row)
            db.commit()
            return payload, False
        return plugin_payload(row), False

    if (
        with_workspace(db.query(PluginInstallation), ws_id, PluginInstallation)
        .filter_by(user_id=user_id)
        .count()
        >= limits.MAX_INSTALLATIONS
    ):
        raise HTTPException(409, "Plugin version storage limit reached")

    row = PluginInstallation(
        workspace_id=ws_id,
        user_id=user_id,
        slug=document.slug,
        version=document.version,
        document=data,
        package_digest=package_digest,
        configuration=bound_values(document.configFields, {}, require=False),
    )
    db.add(row)
    db.flush()
    db.refresh(row)
    payload = plugin_payload(row)
    db.commit()
    return payload, True


def create_run(
    db: Session,
    workspace_id: str,
    user: object,
    plugin_id: object,
    body: object,
) -> tuple[dict, int]:
    ws_id = require_workspace_id(workspace_id)
    user_id = getattr(user, "id")
    db.query(User).filter_by(id=user_id).with_for_update().one()
    installation = owned(db, ws_id, user_id, plugin_id)
    if not installation.enabled:
        raise HTTPException(409, "Enable this plugin before running it")
    document = PluginDocument.model_validate(installation.document)
    inputs = bound_values(document.inputs, getattr(body, "inputs"))
    configuration = bound_values(document.configFields, installation.configuration)
    input_digest = digest(
        {
            "inputs": inputs,
            "configuration": configuration,
            "package": installation.package_digest,
        }
    )
    request_id_str = str(getattr(body, "requestId"))
    existing = (
        with_workspace(db.query(PluginRun), ws_id, PluginRun)
        .filter_by(installation_id=installation.id, request_id=request_id_str)
        .first()
    )
    if existing:
        if existing.input_digest != input_digest:
            raise HTTPException(
                409, "This request ID was used with different inputs or configuration"
            )
        expire_runs(db, ws_id, installation.id)
        db.flush()
        db.refresh(existing)
        result = run_payload(existing, installation)
        db.commit()
        return result, 200

    expire_runs(db, ws_id, installation.id)
    if (
        with_workspace(
            db.query(PluginRun).join(PluginInstallation),
            ws_id,
            PluginRun,
            PluginInstallation,
        )
        .filter(PluginInstallation.user_id == user_id)
        .count()
        >= limits.MAX_RUNS
    ):
        raise HTTPException(409, "Plugin run history storage limit reached")
    if (
        with_workspace(db.query(PluginRun), ws_id, PluginRun)
        .filter(
            PluginRun.installation_id == installation.id,
            PluginRun.status.in_(PENDING),
        )
        .count()
        >= limits.MAX_PENDING_RUNS
    ):
        raise HTTPException(409, "Too many pending runs for this plugin")

    output = None
    if document.execution == "template":
        try:
            output = bounded_json(
                evaluate_template(document.template, {**configuration, **inputs})
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    timestamp = now()
    row = PluginRun(
        workspace_id=ws_id,
        installation_id=installation.id,
        request_id=request_id_str,
        input_digest=input_digest,
        package_digest=installation.package_digest,
        inputs=inputs,
        configuration=configuration,
        status="succeeded" if document.execution == "template" else "queued",
        output=output,
        expires_at=timestamp + timedelta(seconds=limits.RUN_TTL_SECONDS),
        completed_at=timestamp if document.execution == "template" else None,
    )
    db.add(row)
    db.flush()
    db.refresh(row)
    result = run_payload(row, installation)
    db.commit()
    return result, (201 if document.execution == "template" else 202)


def revoke_worker(db: Session, workspace_id: str, row: PluginInstallation) -> None:
    ws_id = require_workspace_id(workspace_id)
    row.worker_key_hash = None
    row.worker_key_prefix = None
    row.worker_key_expires_at = None
    row.worker_last_seen_at = None
    row.worker_generation += 1
    cancel_pending(db, ws_id, row)


def mint_worker(
    db: Session,
    workspace_id: str,
    row: PluginInstallation,
    days: int,
) -> tuple[str, dict]:
    ws_id = require_workspace_id(workspace_id)
    if row.document["execution"] != "service" or not row.enabled:
        raise HTTPException(409, "Enable a service plugin before connecting its worker")
    if row.worker_key_hash:
        revoke_worker(db, ws_id, row)
    else:
        row.worker_generation += 1
    raw = "bwp_worker_" + secrets.token_urlsafe(32)
    row.worker_key_hash = token_hash(raw)
    row.worker_key_prefix = raw[:18]
    row.worker_key_expires_at = now() + timedelta(days=days)
    row.updated_at = now()
    db.flush()
    payload = plugin_payload(row)
    db.commit()
    return raw, payload


def worker_installation(
    db: Session,
    credential: str,
) -> tuple[PluginInstallation, str]:
    """Authenticate an installation-scoped worker key and bind its workspace RLS context."""
    ensure_plugins_rls(db)
    if not credential.startswith("bwp_worker_") or len(credential) > 128:
        raise HTTPException(401, "Invalid service credential")

    hashed = token_hash(credential)
    if getattr(db.get_bind().dialect, "name", "") == "postgresql":
        db.execute(text(f"SET LOCAL ROLE {RLS_SYSTEM_ROLE}"))
    ws_row = db.execute(
        text(
            "SELECT workspace_id FROM plugin_installations WHERE worker_key_hash = :key_hash"
        ),
        {"key_hash": hashed},
    ).fetchone()
    if ws_row is None:
        raise HTTPException(401, "Service credential expired or revoked")

    ws_id = activate_workspace_rls(db, str(ws_row[0]))
    row = (
        with_workspace(db.query(PluginInstallation), ws_id, PluginInstallation)
        .join(User)
        .filter(
            PluginInstallation.worker_key_hash == hashed,
            User.is_active.is_(True),
        )
        .populate_existing()
        .with_for_update(of=PluginInstallation)
        .first()
    )
    if (
        row is None
        or row.worker_key_expires_at is None
        or row.worker_key_expires_at <= now()
    ):
        raise HTTPException(401, "Service credential expired or revoked")
    if row.archived_at or not row.enabled or row.document["execution"] != "service":
        raise HTTPException(403, "This plugin is unavailable")
    context = trace_context.get()
    if context is not None:
        context["user_id"] = row.user_id
    row.worker_last_seen_at = now()
    expire_runs(db, ws_id, row.id)
    return row, ws_id


def worker_run(
    db: Session,
    workspace_id: str,
    installation: PluginInstallation,
    run_id: object,
) -> PluginRun:
    ws_id = require_workspace_id(workspace_id)
    row = (
        with_workspace(db.query(PluginRun), ws_id, PluginRun)
        .filter_by(id=str(run_id), installation_id=installation.id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if row is None:
        raise HTTPException(404, "Run not found")
    return row


def check_lease(
    row: PluginRun,
    installation: PluginInstallation,
    lease_token: str,
    terminal: bool = False,
) -> None:
    if (
        row.worker_generation != installation.worker_generation
        or not secrets.compare_digest(row.lease_hash or "", token_hash(lease_token))
    ):
        raise HTTPException(409, "This service no longer holds the run lease")
    if terminal and row.status in ("succeeded", "failed"):
        return
    if (
        row.status != "running"
        or row.lease_expires_at is None
        or row.lease_expires_at <= now()
        or row.expires_at <= now()
    ):
        raise HTTPException(409, "This run is no longer accepting service results")


def cancel_single_run(row: PluginRun) -> None:
    if can_transition_plugin_run(row.status, "cancelled"):
        transition_plugin_run(row, "cancelled")
        row.completed_at = now()
