"""Google Ads OAuth connect flow and workspace-scoped campaign routes."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from google.ads.googleads.errors import GoogleAdsException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import require_permission
from app.core.oauth_state import (
    create_oauth_state,
    get_oauth_state_cookie_name,
    set_oauth_state_cookie,
    verify_oauth_state_with_workspace,
)
from app.core.token_encryption import decrypt_token, encrypt_token
from app.database import get_db
from app.delivery import docs as delivery_docs
from app.delivery.mutations import (
    MAX_PG_BIGINT,
    abort_mutation_intent,
    begin_mutation_intent,
    commit_confirmed_mutation,
    confirm_mutation_intent,
    find_replayed_mutation_async,
    lock_mutation_object_async,
    mark_mutation_uncertain,
    mutation_fingerprint,
    parse_strict_minor_int,
    validate_budget_guardrails,
    validate_numeric_id,
)
from app.delivery.queue import utcnow
from app.services.google_ads_oauth import (
    GoogleOAuthError,
    build_oauth_url,
    exchange_code_for_tokens,
    normalize_customer_id,
)
from app.services.google_ads_service import (
    GoogleAdsConnectionError,
    GoogleAdsNotConfigured,
    add_negative_keywords as add_google_negative_keywords,
    create_campaign as create_google_campaign,
    enable_campaign as enable_google_campaign,
    get_ad_performance,
    get_campaign_budget as get_google_campaign_budget,
    get_campaign_performance,
    get_valid_access_token,
    list_accessible_customers,
    pause_campaign as pause_google_campaign,
    update_campaign_budget as update_google_campaign_budget,
)
from app.slices.delivery import DeliveryRoute, problem as delivery_problem
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception

from .models import GoogleAdsConnection
from .service import connections_rls_guard, resolve_oauth_callback_workspace

router = APIRouter(dependencies=[Depends(connections_rls_guard)])

PROVIDER = "google-ads"


class CreateCampaignRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    daily_budget_micros: int = Field(gt=0, le=MAX_PG_BIGINT)
    keywords: Optional[List[str]] = None
    contains_eu_political_advertising: bool = False
    confirm: bool = False


class NegativeKeywordsRequest(BaseModel):
    keywords: List[str]
    confirm: bool = False


class ConfirmOnlyRequest(BaseModel):
    confirm: bool = False


class SelectAccountRequest(BaseModel):
    customer_id: str


def _require_confirmed(confirm: bool) -> None:
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This action requires explicit confirmation. Set confirm=true after showing the user a preview.",
        )


def _require_configured() -> None:
    if not settings.google_ads_enabled:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Google Ads is not configured on this server (missing client ID/secret/developer token).",
        )


@router.get("/oauth/start")
async def start_oauth(
    request: Request,
    response: Response,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    """Return the Google consent-screen URL for authenticated browser navigation."""
    _require_configured()
    user_id = getattr(ctx.user, "id")
    state = create_oauth_state(user_id, PROVIDER, workspace_id=ctx.workspace_id)
    set_oauth_state_cookie(response, state, secure=request.url.scheme == "https")
    return {
        "oauth_url": build_oauth_url(
            client_id=settings.GOOGLE_ADS_CLIENT_ID,
            redirect_uri=settings.GOOGLE_ADS_OAUTH_REDIRECT_URI,
            state=state,
        )
    }


@router.get("/oauth/callback")
async def oauth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
    db: Session = Depends(get_db),
):
    """Recover identity from signed state bound to the initiating browser cookie."""
    if error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Google OAuth error: {error}")
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing authorization code")
    if not state:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing OAuth state parameter")

    state_cookie = request.cookies.get(get_oauth_state_cookie_name())
    if not state_cookie:
        raise HTTPException(status_code=400, detail="Missing OAuth state cookie")
    if state_cookie != state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state mismatch between cookie and callback parameter",
        )

    try:
        user_id, state_ws_id = verify_oauth_state_with_workspace(state, PROVIDER)
    except ValueError as exc:
        capture_exception(exc, "google_ads.oauth_callback")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    try:
        tokens = await exchange_code_for_tokens(
            code=code,
            client_id=settings.GOOGLE_ADS_CLIENT_ID,
            client_secret=settings.GOOGLE_ADS_CLIENT_SECRET,
            redirect_uri=settings.GOOGLE_ADS_OAUTH_REDIRECT_URI,
        )
    except GoogleOAuthError as exc:
        capture_exception(exc, "google_ads.oauth_callback")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google did not return a refresh token. Revoke prior access at "
            "https://myaccount.google.com/permissions and try connecting again.",
        )

    try:
        customer_ids = await list_accessible_customers(refresh_token)
    except Exception as exc:
        capture_exception(exc, "google_ads.oauth_callback")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Failed to list Google Ads accounts: {exc}")

    if not customer_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No accessible Google Ads accounts found for this login.")

    ws_id = require_workspace_id(
        resolve_oauth_callback_workspace(db, user_id, x_workspace_id or state_ws_id)
    )
    normalized_customer_ids = list(dict.fromkeys(normalize_customer_id(value) for value in customer_ids))
    encrypted_refresh_token = encrypt_token(refresh_token)
    encrypted_access_token = encrypt_token(tokens["access_token"])
    select_required = len(normalized_customer_ids) > 1

    with_workspace(db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection).filter(
        GoogleAdsConnection.user_id == user_id
    ).update({GoogleAdsConnection.is_active: False}, synchronize_session="fetch")

    for customer_id in normalized_customer_ids:
        connection = (
            with_workspace(db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
            .filter(
                GoogleAdsConnection.user_id == user_id,
                GoogleAdsConnection.customer_id == customer_id,
            )
            .first()
        )
        if connection:
            connection.encrypted_refresh_token = encrypted_refresh_token
            connection.encrypted_access_token = encrypted_access_token
            connection.is_active = not select_required
        else:
            db.add(
                GoogleAdsConnection(
                    workspace_id=ws_id,
                    user_id=user_id,
                    customer_id=customer_id,
                    encrypted_refresh_token=encrypted_refresh_token,
                    encrypted_access_token=encrypted_access_token,
                    is_active=not select_required,
                )
            )
    db.commit()

    frontend_url = settings.FRONTEND_URL.rstrip("/")
    return RedirectResponse(
        url=f"{frontend_url}/google-ads?{'select=1' if select_required else 'connected=1'}"
    )


@router.get("/connection")
def get_connection(ctx: WorkspaceContext = Depends(get_workspace_context)):
    """Current user's Google Ads connection status within the active workspace."""
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connection = (
        with_workspace(ctx.db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(GoogleAdsConnection.user_id == user_id, GoogleAdsConnection.is_active.is_(True))
        .first()
    )
    if not connection:
        return {"connected": False}
    return {
        "connected": True,
        "customer_id": connection.customer_id,
        "account_name": connection.account_name,
        "connected_at": connection.created_at.isoformat() if connection.created_at else None,
    }


@router.get("/connections")
def list_connections(ctx: WorkspaceContext = Depends(get_workspace_context)):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connections = (
        with_workspace(ctx.db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(GoogleAdsConnection.user_id == user_id)
        .order_by(GoogleAdsConnection.customer_id)
        .all()
    )
    return {
        "connections": [
            {
                "customer_id": connection.customer_id,
                "account_name": connection.account_name,
                "selected": connection.is_active,
            }
            for connection in connections
        ]
    }


@router.post("/connection/select")
def select_connection(
    body: SelectAccountRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    customer_id = normalize_customer_id(body.customer_id)
    connection = (
        with_workspace(ctx.db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(
            GoogleAdsConnection.user_id == user_id,
            GoogleAdsConnection.customer_id == customer_id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Google Ads account is not available for this user.",
        )

    with_workspace(ctx.db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection).filter(
        GoogleAdsConnection.user_id == user_id
    ).update({GoogleAdsConnection.is_active: False}, synchronize_session="fetch")
    connection.is_active = True
    ctx.db.flush()
    payload = {
        "connected": True,
        "customer_id": connection.customer_id,
        "account_name": connection.account_name,
        "connected_at": connection.created_at.isoformat() if connection.created_at else None,
    }
    ctx.db.commit()
    return payload


@router.delete("/connection")
def disconnect(ctx: WorkspaceContext = Depends(get_workspace_context)):
    ws_id = require_workspace_id(ctx.workspace_id)
    user_id = getattr(ctx.user, "id")
    connection = (
        with_workspace(ctx.db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(GoogleAdsConnection.user_id == user_id, GoogleAdsConnection.is_active.is_(True))
        .first()
    )
    if connection:
        connection.is_active = False
        ctx.db.commit()
    return {"message": "Disconnected"}


def _get_active_connection(
    db: Session,
    workspace_id: str,
    user_id: str,
) -> GoogleAdsConnection:
    ws_id = require_workspace_id(workspace_id)
    connection = (
        with_workspace(db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(GoogleAdsConnection.user_id == user_id, GoogleAdsConnection.is_active.is_(True))
        .first()
    )
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No connected Google Ads account. Connect one first.",
        )
    return connection


def _clean_google_ads_error(exc: Exception) -> str:
    """Extract a readable message from GoogleAdsException without leaking RPC internals."""
    try:
        failure = exc.failure  # type: ignore[attr-defined]
        messages = [e.message for e in failure.errors if e.message]
        if messages:
            return "; ".join(messages)
    except AttributeError:
        pass
    return "Google Ads API request failed."


def _google_ads_error_status(exc: Exception) -> int:
    message = _clean_google_ads_error(exc).lower()
    access_errors = (
        "developer token is only approved for use with test accounts",
        "customer account can't be accessed",
        "caller does not have permission",
    )
    if any(fragment in message for fragment in access_errors):
        return status.HTTP_403_FORBIDDEN
    return status.HTTP_502_BAD_GATEWAY


@router.get("/campaigns")
async def get_campaigns(
    date_preset: str = "last_30d",
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    """Campaign performance for the active workspace Google Ads connection."""
    _require_configured()
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        campaigns = await get_campaign_performance(refresh_token, connection.customer_id, date_preset=date_preset)
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.get_campaigns")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.get_campaigns")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.get_campaigns")
        raise HTTPException(status_code=_google_ads_error_status(exc), detail=_clean_google_ads_error(exc))
    return {"customer_id": connection.customer_id, "campaigns": campaigns}


@router.get("/campaigns/{campaign_id}/ads")
async def get_campaign_ads(
    campaign_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    """Ad-level performance for a single Google Ads campaign."""
    _require_configured()
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        ads = await get_ad_performance(refresh_token, connection.customer_id, campaign_id)
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.get_campaign_ads")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.get_campaign_ads")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.get_campaign_ads")
        raise HTTPException(status_code=_google_ads_error_status(exc), detail=_clean_google_ads_error(exc))
    return {"campaign_id": campaign_id, "ads": ads}


@router.post("/campaigns", status_code=status.HTTP_201_CREATED)
async def create_campaign(
    body: CreateCampaignRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _perm: User = Depends(require_permission("campaigns:write")),
):
    """Create a paused Search campaign after explicit caller confirmation."""
    _require_confirmed(body.confirm)
    if (
        settings.max_daily_budget_micros > 0
        and body.daily_budget_micros > settings.max_daily_budget_micros
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Daily budget ({body.daily_budget_micros} micros) exceeds server maximum ({settings.max_daily_budget_micros} micros).",
        )
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    _require_configured()
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        result = await create_google_campaign(
            refresh_token,
            connection.customer_id,
            name=body.name,
            daily_budget_micros=body.daily_budget_micros,
            keywords=body.keywords,
            contains_eu_political_advertising=body.contains_eu_political_advertising,
        )
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.create_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.create_campaign")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.create_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_clean_google_ads_error(exc))
    return result


@router.post("/campaigns/{campaign_id}/pause")
async def pause_campaign(
    campaign_id: str,
    body: ConfirmOnlyRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _perm: User = Depends(require_permission("campaigns:write")),
):
    _require_confirmed(body.confirm)
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    _require_configured()
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        result = await pause_google_campaign(refresh_token, connection.customer_id, campaign_id)
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.pause_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.pause_campaign")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.pause_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_clean_google_ads_error(exc))
    return result


@router.post("/campaigns/{campaign_id}/enable")
async def enable_campaign(
    campaign_id: str,
    body: ConfirmOnlyRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _perm: User = Depends(require_permission("campaigns:write")),
):
    """Activate a Google Ads campaign after explicit caller confirmation."""
    _require_confirmed(body.confirm)
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    _require_configured()
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        result = await enable_google_campaign(refresh_token, connection.customer_id, campaign_id)
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.enable_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.enable_campaign")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.enable_campaign")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_clean_google_ads_error(exc))
    return result


@router.post("/campaigns/{campaign_id}/negative-keywords")
async def add_negative_keywords(
    campaign_id: str,
    body: NegativeKeywordsRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    _perm: User = Depends(require_permission("campaigns:write")),
):
    _require_confirmed(body.confirm)
    connection = _get_active_connection(ctx.db, ctx.workspace_id, getattr(ctx.user, "id"))
    _require_configured()
    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
        await get_valid_access_token(ctx.db, connection)
        result = await add_google_negative_keywords(
            refresh_token,
            connection.customer_id,
            campaign_id,
            body.keywords,
        )
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.add_negative_keywords")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.add_negative_keywords")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.add_negative_keywords")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_clean_google_ads_error(exc))
    return result


class GoogleCampaignBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: str = Field(min_length=1, max_length=40)
    daily_budget_micros: StrictInt = Field(gt=0, le=MAX_PG_BIGINT)
    request_key: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=500)
    confirm_large_delta: StrictBool = False

    @field_validator("customer_id")
    @classmethod
    def valid_customer_id(cls, value: str) -> str:
        cleaned = normalize_customer_id(value)
        if not cleaned or not cleaned.isdigit():
            raise ValueError("Invalid customer_id")
        return cleaned

    @field_validator("request_key", "reason")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned


class GoogleCampaignBudgetResponse(BaseModel):
    object_type: Literal["campaign"]
    object_id: str
    customer_id: str
    previous_budget_micros: int
    daily_budget_micros: int
    request_key: str
    replayed: bool
    updated_at: datetime


def _is_google_write_uncertain(exc: Exception) -> bool:
    if isinstance(exc, GoogleAdsException):
        error = getattr(exc, "error", None)
        code = getattr(error, "code", None)
        if callable(code):
            code = code()
        name = getattr(code, "name", str(code or "")).upper()
        if any(
            definite in name
            for definite in (
                "INVALID_ARGUMENT",
                "PERMISSION_DENIED",
                "UNAUTHENTICATED",
                "NOT_FOUND",
                "FAILED_PRECONDITION",
            )
        ):
            return False
        return True
    return True


GOOGLE_PARITY_ERROR_RESPONSES = {
    401: delivery_docs.ERROR_RESPONSES[401],
    403: delivery_docs.ERROR_RESPONSES[403],
    404: delivery_docs.NOT_FOUND[404],
    409: delivery_docs.CONFLICT[409],
    422: delivery_docs.ERROR_RESPONSES[422],
    502: {
        "model": delivery_docs.DeliveryError,
        "description": "GOOGLE_READ_FAILED / GOOGLE_WRITE_FAILED / GOOGLE_WRITE_UNKNOWN.",
    },
    503: {
        "model": delivery_docs.DeliveryError,
        "description": "PROVIDER_NOT_CONFIGURED: Google Ads credentials are not configured on this server.",
    },
}


agent_router = APIRouter(route_class=DeliveryRoute, dependencies=[Depends(connections_rls_guard)])


@agent_router.patch(
    "/campaigns/{campaign_id}/budget",
    response_model=GoogleCampaignBudgetResponse,
    responses=GOOGLE_PARITY_ERROR_RESPONSES,
    description=(
        "Requires platform:write and campaigns:write. Idempotently update a dedicated daily Google Ads "
        "campaign budget in integer micros with a 50% delta guardrail. Rejects explicitly shared and non-DAILY budgets."
    ),
)
async def update_campaign_budget(
    campaign_id: str,
    body: GoogleCampaignBudgetRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    current_user: User = Depends(require_permission("campaigns:write")),
):
    db = ctx.db
    ws_id = require_workspace_id(ctx.workspace_id)
    safe_campaign_id = validate_numeric_id(campaign_id, "campaign_id")
    fingerprint = mutation_fingerprint(
        {
            "platform": "google",
            "action": "budget_update",
            "object_type": "campaign",
            "object_id": safe_campaign_id,
            "account_id": body.customer_id,
            "daily_budget_micros": body.daily_budget_micros,
            "reason": body.reason,
            "confirm_large_delta": body.confirm_large_delta,
        }
    )
    replayed = await find_replayed_mutation_async(
        db, current_user.id, body.request_key, fingerprint
    )
    if replayed is not None:
        return replayed

    connection = (
        with_workspace(db.query(GoogleAdsConnection), ws_id, GoogleAdsConnection)
        .filter(
            GoogleAdsConnection.user_id == current_user.id,
            GoogleAdsConnection.customer_id == body.customer_id,
            GoogleAdsConnection.is_active.is_(True),
        )
        .first()
    )
    if not connection:
        delivery_problem(404, "NOT_FOUND", "Google Ads customer account not found")
    if not settings.google_ads_enabled:
        delivery_problem(
            503,
            "PROVIDER_NOT_CONFIGURED",
            "Google Ads is not configured on this server",
        )

    await lock_mutation_object_async(
        db, "google", connection.customer_id, "campaign", safe_campaign_id
    )

    try:
        try:
            refresh_token = decrypt_token(connection.encrypted_refresh_token)
        except ValueError as exc:
            raise GoogleAdsConnectionError(
                "Stored Google Ads credentials could not be decrypted; reconnect Google Ads."
            ) from exc
        await get_valid_access_token(db, connection, isolate_commit=True)
        current = await get_google_campaign_budget(
            refresh_token, connection.customer_id, safe_campaign_id
        )
    except GoogleAdsConnectionError as exc:
        capture_exception(exc, "google_ads.update_campaign_budget")
        delivery_problem(
            404 if "not found" in str(exc).lower() else 502,
            "GOOGLE_READ_FAILED",
            str(exc),
        )
    except GoogleAdsNotConfigured as exc:
        capture_exception(exc, "google_ads.update_campaign_budget")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.update_campaign_budget")
        delivery_problem(502, "GOOGLE_READ_FAILED", _clean_google_ads_error(exc))

    if current.get("explicitly_shared") is True:
        delivery_problem(
            422,
            "BUDGET_SHARED_UNSUPPORTED",
            "This Google Ads campaign uses an explicitly shared budget; single-campaign budget updates are not supported",
        )
    period = current.get("period")
    if period is not None and str(period).strip().upper() not in {"", "DAILY"}:
        delivery_problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            f"Google Ads campaign budget period '{period}' is not supported; only DAILY budgets may be updated",
        )
    total_amount_micros = parse_strict_minor_int(
        current.get("total_amount_micros"),
        label="total_amount_micros",
        required=False,
        error_code="GOOGLE_READ_FAILED",
    )
    if total_amount_micros is not None and total_amount_micros > 0:
        delivery_problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            "This Google Ads campaign uses a total/lifetime budget; daily budget updates are not supported",
        )
    previous_budget_micros = parse_strict_minor_int(
        current.get("daily_budget_micros"),
        label="daily_budget_micros",
        required=True,
        error_code="GOOGLE_READ_FAILED",
    )
    if previous_budget_micros == 0:
        delivery_problem(
            422,
            "BUDGET_MODE_UNSUPPORTED",
            "Google Ads campaign does not have a positive daily budget amount",
        )
    budget_resource_name = str(current.get("budget_resource_name") or "").strip()
    if not budget_resource_name:
        delivery_problem(
            502,
            "GOOGLE_READ_FAILED",
            "Google Ads did not return a campaign budget resource name",
        )

    await lock_mutation_object_async(
        db, "google", connection.customer_id, "budget", budget_resource_name
    )

    validate_budget_guardrails(
        new_budget_minor=body.daily_budget_micros,
        previous_budget_minor=previous_budget_micros,
        min_daily_budget_minor=None,
        confirm_large_delta=body.confirm_large_delta,
        max_daily_budget_minor=settings.max_daily_budget_micros,
    )

    intent = begin_mutation_intent(
        db,
        platform="google",
        owner_id=current_user.id,
        actor_id=current_user.id,
        account_id=connection.customer_id,
        object_type="campaign",
        object_id=safe_campaign_id,
        action="budget_update",
        request_key=body.request_key,
        request_hash=fingerprint,
        reason=body.reason,
        previous_budget_minor=previous_budget_micros,
        new_budget_minor=body.daily_budget_micros,
        workspace_id=ws_id,
    )

    try:
        await update_google_campaign_budget(
            refresh_token,
            connection.customer_id,
            budget_resource_name,
            body.daily_budget_micros,
        )
    except GoogleAdsNotConfigured as exc:
        abort_mutation_intent(db, intent)
        capture_exception(exc, "google_ads.update_campaign_budget")
        delivery_problem(503, "PROVIDER_NOT_CONFIGURED", str(exc))
    except GoogleAdsException as exc:
        capture_exception(exc, "google_ads.update_campaign_budget")
        if _is_google_write_uncertain(exc):
            mark_mutation_uncertain(db, intent)
            delivery_problem(502, "GOOGLE_WRITE_UNKNOWN", _clean_google_ads_error(exc))
        abort_mutation_intent(db, intent)
        delivery_problem(502, "GOOGLE_WRITE_FAILED", _clean_google_ads_error(exc))
    except (GoogleAdsConnectionError, Exception) as exc:
        capture_exception(exc, "google_ads.update_campaign_budget")
        mark_mutation_uncertain(db, intent)
        delivery_problem(502, "GOOGLE_WRITE_UNKNOWN", str(exc))

    now_ts = utcnow()
    response_payload = {
        "object_type": "campaign",
        "object_id": safe_campaign_id,
        "customer_id": connection.customer_id,
        "previous_budget_micros": previous_budget_micros,
        "daily_budget_micros": body.daily_budget_micros,
        "request_key": body.request_key,
        "replayed": False,
        "updated_at": now_ts.isoformat().replace("+00:00", "Z"),
    }
    confirm_mutation_intent(
        db,
        intent,
        response_payload=response_payload,
        new_budget_minor=body.daily_budget_micros,
    )
    replayed_on_commit = commit_confirmed_mutation(
        db,
        intent,
        write_unknown_code="GOOGLE_WRITE_UNKNOWN",
        owner_id=current_user.id,
        request_key=body.request_key,
        fingerprint=fingerprint,
    )
    return replayed_on_commit if replayed_on_commit is not None else response_payload


router.include_router(agent_router)
