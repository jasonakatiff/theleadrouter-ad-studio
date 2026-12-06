"""Read-only agent diagnostics and authenticated feedback routes for telemetry slice."""

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import (
    APIKeyHeader,
    HTTPAuthorizationCredentials,
    OAuth2PasswordBearer,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.deps import get_browser_user, get_current_user
from app.database import get_db
from app.slices.platform import User
from app.telemetry.runtime import emit, trace_context

from .service import (
    build_capabilities_payload,
    create_feedback_entry,
    fail,
    ingest_client_batch,
    limit_rate,
    query_telemetry_errors,
    query_telemetry_events,
    query_telemetry_metrics,
    query_telemetry_trace,
    read_telemetry_health,
    require_admin,
)


class TelemetryRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route_handler(request):
            try:
                return await handler(request)
            except HTTPException as exc:
                detail = (
                    exc.detail
                    if isinstance(exc.detail, dict) and "error" in exc.detail
                    else {
                        "error": {
                            "code": (
                                "AUTH_REQUIRED"
                                if exc.status_code == 401
                                else "REQUEST_REJECTED"
                            ),
                            "message": str(exc.detail),
                            "details": None,
                        }
                    }
                )
                return JSONResponse(
                    status_code=exc.status_code,
                    content=detail,
                    headers={**(exc.headers or {}), "Cache-Control": "no-store"},
                )
            except RequestValidationError as exc:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": "Check the request fields.",
                            "details": [
                                {"location": list(error["loc"]), "type": error["type"]}
                                for error in exc.errors()
                            ],
                        }
                    },
                    headers={"Cache-Control": "no-store"},
                )

        return route_handler


router = APIRouter(route_class=TelemetryRoute)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


async def principal(
    request: Request,
    response: Response,
    key: Optional[str] = Depends(api_key_header),
    token: Optional[str] = Depends(bearer),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    raw = key or token
    if not raw or len(raw) > 4096:
        fail(
            401,
            "AUTH_REQUIRED",
            "Provide a user API key or session token in Authorization: Bearer.",
        )
    user = await get_current_user(
        request,
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw),
        db=db,
    )
    if not user.is_active:
        fail(403, "INACTIVE_USER", "An active account is required.")
    ctx = trace_context.get()
    if ctx is not None:
        ctx["user_id"] = user.id
    return user


def reader(request: Request, user: User = Depends(principal)):
    require_admin(user)
    limit_rate(("read", user.id), 240)
    emit(
        "audit",
        "telemetry.read",
        attributes={
            "route": request.url.path,
            "key_id": getattr(request.state, "api_key_id", None),
        },
    )
    return user


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClientEvent(StrictModel):
    name: Literal[
        "browser.error",
        "browser.rejection",
        "browser.render_error",
        "browser.request",
        "browser.navigation",
        "browser.web_vital",
        "browser.toast",
    ]
    level: Literal["info", "warning", "error"] = "info"
    message: Optional[str] = Field(default=None, max_length=2000)
    page: Optional[str] = Field(default=None, max_length=500)
    trace_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    request_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    duration_ms: Optional[float] = Field(
        default=None, ge=0, le=86400000, allow_inf_nan=False
    )
    status_code: Optional[int] = Field(default=None, ge=0, le=599)
    occurred_at: Optional[datetime] = None


class ClientBatch(StrictModel):
    events: list[ClientEvent] = Field(min_length=1, max_length=20)


class FeedbackCreate(StrictModel):
    message: str = Field(min_length=3, max_length=2000)
    category: Literal["bug", "idea", "question"] = "bug"
    page: Optional[str] = Field(default=None, max_length=500)
    trace_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    session_id: Optional[UUID] = None


@router.get("/capabilities")
def capabilities(request: Request, user: User = Depends(reader)):
    key_scopes = getattr(request.state, "api_key_scopes", None)
    return build_capabilities_payload(key_scopes)


@router.get("/events")
def events(
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    level: Optional[Literal["info", "warning", "error"]] = None,
    kind: Optional[str] = Query(None, max_length=32),
    trace_id: Optional[str] = Query(None, pattern=r"^[0-9a-f]{32}$"),
    request_id: Optional[UUID] = None,
    session_id: Optional[UUID] = None,
    user_id: Optional[UUID] = None,
    fingerprint: Optional[str] = Query(None, pattern=r"^[0-9a-f]{64}$"),
    environment: Optional[str] = Query(None, max_length=80),
    release: Optional[str] = Query(None, max_length=80),
    status_code: Optional[int] = Query(None, ge=100, le=599),
    min_duration_ms: Optional[float] = Query(None, ge=0, le=86400000),
    q: Optional[str] = Query(None, min_length=2, max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10000),
    user: User = Depends(reader),
    db: Session = Depends(get_db),
):
    return query_telemetry_events(
        db,
        since=since,
        until=until,
        filters={
            "level": level,
            "kind": kind,
            "trace_id": trace_id,
            "request_id": request_id,
            "session_id": session_id,
            "user_id": user_id,
            "fingerprint": fingerprint,
            "environment": environment,
            "release": release,
        },
        status_code=status_code,
        min_duration_ms=min_duration_ms,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/traces/{trace_id}")
def trace(
    trace_id: UUID,
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0, le=10000),
    user: User = Depends(reader),
    db: Session = Depends(get_db),
):
    return query_telemetry_trace(db, trace_id.hex, limit, offset)


@router.get("/errors")
def errors(
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10000),
    user: User = Depends(reader),
    db: Session = Depends(get_db),
):
    return query_telemetry_errors(db, since, until, limit, offset)


@router.get("/metrics")
def metrics(
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    user: User = Depends(reader),
    db: Session = Depends(get_db),
):
    return query_telemetry_metrics(db, since, until)


@router.get("/health")
def health(user: User = Depends(reader), db: Session = Depends(get_db)):
    return read_telemetry_health(db)


@router.post("/client-events", status_code=202)
def client_events(body: ClientBatch, user: User = Depends(get_browser_user)):
    return ingest_client_batch(user.id, body)


@router.post("/feedback", status_code=201)
def feedback(
    body: FeedbackCreate,
    user: User = Depends(principal),
    db: Session = Depends(get_db),
):
    if getattr(user, "id", None) is None:
        fail(401, "AUTH_REQUIRED", "Authenticated user required.")
    scopes = getattr(user, "_api_key_scopes", None)
    del scopes
    return create_feedback_entry(db, user.id, body)
