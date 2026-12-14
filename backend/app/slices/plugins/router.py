"""Workspace-scoped routes for private plugin packages and leased worker jobs."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import secrets
from uuid import UUID

import app as app_pkg
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.api.v1.campaign_settings import SettingsRoute, failure
from app.core import plugin_config as limits
from app.core.deps import get_browser_user
from app.database import get_db
from app.schemas.platform import PlatformError
from app.schemas.plugins import (
    ClaimResult,
    HeartbeatResult,
    LeaseRequest,
    PluginDocument,
    PluginList,
    PluginPatch,
    PluginResult,
    RunCreate,
    RunList,
    RunResult,
    WorkerJobList,
    WorkerKeyCreate,
    WorkerKeyResult,
    WorkerResult,
)
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace

from . import service
from .models import PluginInstallation, PluginRun
from .state_machine import can_transition_plugin_run, transition_plugin_run


class PluginRoute(SettingsRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request):
            data = bytearray()
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > limits.MAX_REQUEST_BYTES:
                    return failure(
                        413,
                        "PAYLOAD_TOO_LARGE",
                        "Plugin requests must be 256 KB or smaller",
                    )
            request._body = bytes(data)
            try:
                response = await handler(request)
            except RecursionError:
                response = failure(
                    422, "VALIDATION_ERROR", "Plugin data is nested too deeply"
                )
            response.headers["Cache-Control"] = "no-store"
            return response

        return route


responses = {code: {"model": PlatformError} for code in (401, 403, 404, 409, 413, 422)}
router = APIRouter(
    route_class=PluginRoute,
    dependencies=[Depends(service.plugins_rls_guard)],
    responses=responses,
)
worker_router = APIRouter(
    route_class=PluginRoute,
    dependencies=[Depends(service.plugins_rls_guard)],
    responses=responses,
)
worker_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="PluginWorkerBearer",
    description="Installation-scoped bwp_worker_ credential. No general platform or advertising permissions.",
)


def _examples_dir() -> Path:
    return Path(app_pkg.__file__).resolve().parent / "plugin_examples"


def worker_credential(
    credentials: HTTPAuthorizationCredentials | None = Depends(worker_bearer),
) -> str:
    if credentials is None:
        raise HTTPException(401, "Service credential required")
    return credentials.credentials


@router.post("/validate", response_model=PluginDocument)
def validate_package(
    body: PluginDocument,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return body


@router.get("/examples", response_model=list[PluginDocument])
def examples(ctx: WorkspaceContext = Depends(get_workspace_context)):
    folder = _examples_dir()
    return [
        PluginDocument.model_validate_json(path.read_text())
        for path in sorted(folder.glob("*.json"))
    ]


@router.get("/example-worker", response_class=Response)
def example_worker(ctx: WorkspaceContext = Depends(get_workspace_context)):
    path = _examples_dir() / "plugin-worker.py"
    return Response(
        path.read_text(),
        media_type="text/x-python",
        headers={"Content-Disposition": 'attachment; filename="plugin-worker.py"'},
    )


@router.get("", response_model=PluginList)
def list_plugins(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    query = with_workspace(
        ctx.db.query(PluginInstallation), ws_id, PluginInstallation
    ).filter_by(user_id=user_id, archived_at=None)
    total = query.count()
    rows = (
        query.order_by(PluginInstallation.created_at.desc(), PluginInstallation.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "data": [service.plugin_payload(row) for row in rows],
        "pagination": service.pagination(total, limit, offset, len(rows)),
    }


@router.post("", response_model=PluginResult, status_code=201)
def install_plugin(
    body: PluginDocument,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    payload, created = service.install(ctx.db, ctx.workspace_id, ctx.user, body)
    response.status_code = 201 if created else 200
    return {"data": payload}


@router.get("/runs", response_model=RunList)
def list_runs(
    pluginId: UUID | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    query = with_workspace(
        ctx.db.query(PluginRun, PluginInstallation).join(PluginInstallation),
        ws_id,
        PluginRun,
        PluginInstallation,
    ).filter(PluginInstallation.user_id == user_id)
    if pluginId:
        query = query.filter(PluginRun.installation_id == str(pluginId))
    total = query.count()
    rows = (
        query.order_by(PluginRun.created_at.desc(), PluginRun.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    for installation_id in sorted({installation.id for _, installation in rows}):
        service.expire_runs(ctx.db, ws_id, installation_id)
    ctx.db.flush()
    for run_row, _ in rows:
        ctx.db.refresh(run_row)
    items = [service.run_payload(row, installation) for row, installation in rows]
    ctx.db.commit()
    return {
        "data": items,
        "pagination": service.pagination(total, limit, offset, len(items)),
    }


@router.get("/runs/{run_id}", response_model=RunResult)
def read_run(
    run_id: UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    installation, row = service.owned_run(
        ctx.db, ctx.workspace_id, getattr(ctx.user, "id"), run_id
    )
    result = service.run_payload(row, installation)
    ctx.db.commit()
    return {"data": result}


@router.post("/runs/{run_id}/cancel", response_model=RunResult)
def cancel_run(
    run_id: UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    installation, row = service.owned_run(
        ctx.db, ctx.workspace_id, getattr(ctx.user, "id"), run_id
    )
    service.cancel_single_run(row)
    result = service.run_payload(row, installation)
    ctx.db.commit()
    return {"data": result}


@router.get("/{plugin_id}", response_model=PluginResult)
def get_plugin(
    plugin_id: UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    row = service.owned(
        ctx.db, ctx.workspace_id, getattr(ctx.user, "id"), plugin_id
    )
    return {"data": service.plugin_payload(row)}


@router.get("/{plugin_id}/package", response_model=PluginDocument)
def export_package(
    plugin_id: UUID,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    row = service.owned(
        ctx.db, ctx.workspace_id, getattr(ctx.user, "id"), plugin_id
    )
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{row.slug}-{row.version}.json"'
    )
    return row.document


@router.patch("/{plugin_id}", response_model=PluginResult)
def update_plugin(
    plugin_id: UUID,
    body: PluginPatch,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    row = service.owned(ctx.db, ws_id, getattr(ctx.user, "id"), plugin_id)
    if body.configuration is not None:
        document = PluginDocument.model_validate(row.document)
        row.configuration = service.bound_values(
            document.configFields, body.configuration, require=False
        )
    if body.enabled is not None:
        row.enabled = body.enabled
        if not row.enabled:
            service.revoke_worker(ctx.db, ws_id, row)
    row.updated_at = service.now()
    ctx.db.flush()
    payload = service.plugin_payload(row)
    ctx.db.commit()
    return {"data": payload}


@router.delete("/{plugin_id}", response_model=PluginResult)
def uninstall_plugin(
    plugin_id: UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    row = service.owned(ctx.db, ws_id, getattr(ctx.user, "id"), plugin_id)
    service.revoke_worker(ctx.db, ws_id, row)
    row.archived_at = service.now()
    row.enabled = False
    ctx.db.flush()
    payload = service.plugin_payload(row)
    ctx.db.commit()
    return {"data": payload}


@router.post(
    "/{plugin_id}/runs",
    response_model=RunResult,
    status_code=202,
    responses={200: {"model": RunResult}, 201: {"model": RunResult}},
)
def start_run(
    plugin_id: UUID,
    body: RunCreate,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    result, code = service.create_run(
        ctx.db, ctx.workspace_id, ctx.user, plugin_id, body
    )
    response.status_code = code
    return {"data": result}


@router.post("/{plugin_id}/worker-key", response_model=WorkerKeyResult, status_code=201)
def connect_worker(
    plugin_id: UUID,
    body: WorkerKeyCreate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _browser_user: User = Depends(get_browser_user),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    row = service.owned(ctx.db, ws_id, getattr(ctx.user, "id"), plugin_id)
    raw, payload = service.mint_worker(ctx.db, ws_id, row, body.expiresInDays)
    return {"data": payload, "workerKey": raw}


@router.delete("/{plugin_id}/worker-key", response_model=PluginResult)
def disconnect_worker(
    plugin_id: UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _browser_user: User = Depends(get_browser_user),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    row = service.owned(ctx.db, ws_id, getattr(ctx.user, "id"), plugin_id)
    service.revoke_worker(ctx.db, ws_id, row)
    ctx.db.flush()
    payload = service.plugin_payload(row)
    ctx.db.commit()
    return {"data": payload}


@worker_router.get("/jobs", response_model=WorkerJobList)
def worker_jobs(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    credential: str = Depends(worker_credential),
    db: Session = Depends(get_db),
):
    installation, ws_id = service.worker_installation(db, credential)
    query = with_workspace(db.query(PluginRun), ws_id, PluginRun).filter_by(
        installation_id=installation.id, status="queued"
    )
    total = query.count()
    rows = (
        query.order_by(PluginRun.created_at, PluginRun.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    result = {
        "data": [
            {
                "id": row.id,
                "pluginId": row.installation_id,
                "createdAt": row.created_at,
                "expiresAt": row.expires_at,
            }
            for row in rows
        ],
        "pagination": service.pagination(total, limit, offset, len(rows)),
    }
    db.commit()
    return result


@worker_router.post("/jobs/{run_id}/claim", response_model=ClaimResult)
def claim_job(
    run_id: UUID,
    credential: str = Depends(worker_credential),
    db: Session = Depends(get_db),
):
    installation, ws_id = service.worker_installation(db, credential)
    row = service.worker_run(db, ws_id, installation, run_id)
    if not can_transition_plugin_run(row.status, "running"):
        raise HTTPException(409, "This job is no longer queued")
    lease = secrets.token_urlsafe(32)
    transition_plugin_run(row, "running")
    row.lease_hash = service.token_hash(lease)
    row.worker_generation = installation.worker_generation
    row.lease_expires_at = min(
        row.expires_at, service.now() + timedelta(seconds=limits.LEASE_SECONDS)
    )
    result = {
        "data": service.run_payload(row, installation),
        "leaseToken": lease,
        "leaseExpiresAt": row.lease_expires_at,
    }
    db.commit()
    return result


@worker_router.post("/jobs/{run_id}/heartbeat", response_model=HeartbeatResult)
def heartbeat(
    run_id: UUID,
    body: LeaseRequest,
    credential: str = Depends(worker_credential),
    db: Session = Depends(get_db),
):
    installation, ws_id = service.worker_installation(db, credential)
    row = service.worker_run(db, ws_id, installation, run_id)
    service.check_lease(row, installation, body.leaseToken)
    row.lease_expires_at = min(
        row.expires_at, service.now() + timedelta(seconds=limits.LEASE_SECONDS)
    )
    result = {"leaseExpiresAt": row.lease_expires_at}
    db.commit()
    return result


@worker_router.post("/jobs/{run_id}/result", response_model=RunResult)
def complete_job(
    run_id: UUID,
    body: WorkerResult,
    credential: str = Depends(worker_credential),
    db: Session = Depends(get_db),
):
    installation, ws_id = service.worker_installation(db, credential)
    row = service.worker_run(db, ws_id, installation, run_id)
    service.check_lease(row, installation, body.leaseToken, terminal=True)
    state = "failed" if body.failed else "succeeded"
    output = None if body.failed else body.output
    if row.status in ("succeeded", "failed"):
        if row.status != state or service.digest(row.output) != service.digest(output):
            raise HTTPException(409, "This run already has a different result")
    else:
        transition_plugin_run(row, state)
        row.output = output
        row.error = "The service failed to complete this run." if body.failed else None
        row.completed_at = service.now()
    result = service.run_payload(row, installation)
    db.commit()
    return {"data": result}
