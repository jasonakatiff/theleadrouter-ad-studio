"""TikTok Marketing API adapter.

TikTok has no supported Python client in this project, so this module keeps the
HTTP contract in one place. API version/base URL is configurable because TikTok
periodically versions Open API endpoints. OAuth tokens are encrypted by callers
before persistence; this service only handles provider requests.
"""
from app.telemetry.runtime import capture_exception
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.token_encryption import decrypt_token, encrypt_token
from app.models import TikTokAdsConnection

TIKTOK_AUTHORIZE_URL = "https://business-api.tiktok.com/portal/auth"
REFRESH_WINDOW = timedelta(minutes=5)
ZERO_DECIMAL_CURRENCIES = frozenset(
    {
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "HUF",
        "IDR",
        "ISK",
        "JPY",
        "KMF",
        "KRW",
        "MGA",
        "PYG",
        "RWF",
        "TWD",
        "UGX",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    }
)
THREE_DECIMAL_CURRENCIES = frozenset(
    {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
)


def minor_exponent_for_currency(currency: Optional[str]) -> int:
    if not currency:
        return 2
    code = str(currency).strip().upper()
    if code in ZERO_DECIMAL_CURRENCIES:
        return 0
    if code in THREE_DECIMAL_CURRENCIES:
        return 3
    return 2


def serialize_tiktok_json(payload: Any) -> str:
    """Serialize payload to JSON preserving exact Decimal numbers without IEEE-754 float drift."""
    if isinstance(payload, Decimal):
        return format(payload, "f")
    if isinstance(payload, dict):
        items = [
            f"{json.dumps(str(k))}:{serialize_tiktok_json(v)}"
            for k, v in payload.items()
        ]
        return "{" + ",".join(items) + "}"
    if isinstance(payload, list):
        return "[" + ",".join(serialize_tiktok_json(v) for v in payload) + "]"
    return json.dumps(payload)


def _decode_tiktok_response(response: httpx.Response) -> dict:
    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str):
        return json.loads(raw_text, parse_float=Decimal)
    return response.json()


class TikTokAdsNotConfigured(Exception):
    pass


class TikTokAdsApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        uncertain: bool = False,
        status_code: Optional[int] = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.uncertain = uncertain
        self.status_code = status_code


def _require_configured() -> None:
    if not settings.tiktok_ads_enabled:
        raise TikTokAdsNotConfigured(
            "TikTok Ads is not configured. Set TIKTOK_ADS_APP_ID and TIKTOK_ADS_APP_SECRET after "
            "your TikTok for Business developer app receives Marketing API access."
        )


def _url(path: str) -> str:
    return f"{settings.TIKTOK_ADS_API_BASE_URL.rstrip('/')}/{path.lstrip('/')}"


def build_oauth_url(redirect_uri: str, state: str) -> str:
    _require_configured()
    params = {
        'app_id': settings.TIKTOK_ADS_APP_ID,
        'redirect_uri': redirect_uri,
        'state': state,
    }
    return f"{TIKTOK_AUTHORIZE_URL}?{urlencode(params)}"


async def _post(path: str, payload: dict, access_token: Optional[str] = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if access_token:
        headers["Access-Token"] = access_token
    encoded_body = serialize_tiktok_json(payload).encode("utf-8")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                _url(path), content=encoded_body, headers=headers
            )
    except httpx.HTTPError as exc:
        capture_exception(exc, "tiktok_ads_service._post")
        raise TikTokAdsApiError(
            f"TikTok Ads request failed due to network error: {exc}",
            retryable=True,
            uncertain=True,
        ) from exc
    try:
        body = _decode_tiktok_response(response)
    except ValueError as exc:
        capture_exception(exc, "tiktok_ads_service._post")
        raise TikTokAdsApiError(
            f"TikTok Ads returned an invalid response (HTTP {response.status_code}).",
            retryable=response.status_code >= 500,
            uncertain=True,
            status_code=response.status_code,
        ) from exc
    if response.status_code >= 400 or body.get("code") not in (None, 0):
        message = body.get("message") or body.get("msg") or f"HTTP {response.status_code}"
        raise TikTokAdsApiError(
            f"TikTok Ads API request failed: {message}",
            retryable=response.status_code >= 500 or response.status_code == 429,
            uncertain=response.status_code >= 500,
            status_code=response.status_code,
        )
    return body.get("data", body)


async def exchange_code_for_tokens(code: str) -> dict:
    _require_configured()
    return await _post("oauth2/access_token/", {
        "app_id": settings.TIKTOK_ADS_APP_ID,
        "secret": settings.TIKTOK_ADS_APP_SECRET,
        "auth_code": code,
    })


async def refresh_access_token(refresh_token: str) -> dict:
    _require_configured()
    return await _post("oauth2/refresh_token/", {
        "app_id": settings.TIKTOK_ADS_APP_ID,
        "secret": settings.TIKTOK_ADS_APP_SECRET,
        "refresh_token": refresh_token,
    })


async def get_valid_access_token(
    db: Session,
    connection: TikTokAdsConnection,
    *,
    isolate_commit: bool = False,
) -> str:
    _require_configured()
    now = datetime.now(timezone.utc)
    expires_at_raw = connection.access_token_expires_at
    if expires_at_raw is not None and expires_at_raw.tzinfo is None:
        expires_at_raw = expires_at_raw.replace(tzinfo=timezone.utc)
    # TikTok oauth2/access_token issues long-lived tokens with no expiry or refresh token.
    # Only refresh when access token is missing or an explicit expiry is within REFRESH_WINDOW.
    needs_refresh = (
        not connection.encrypted_access_token
        or (expires_at_raw is not None and expires_at_raw - now < REFRESH_WINDOW)
    )
    if not needs_refresh:
        try:
            return decrypt_token(connection.encrypted_access_token)
        except ValueError as exc:
            raise TikTokAdsApiError(
                "Stored TikTok Ads access token could not be decrypted; reconnect TikTok Ads."
            ) from exc

    if not connection.encrypted_refresh_token:
        raise TikTokAdsApiError(
            "TikTok Ads access token has expired and no refresh token is stored; reconnect TikTok Ads."
        )
    try:
        raw_refresh = decrypt_token(connection.encrypted_refresh_token)
    except ValueError as exc:
        raise TikTokAdsApiError(
            "Stored TikTok Ads refresh token could not be decrypted; reconnect TikTok Ads."
        ) from exc

    refreshed = await refresh_access_token(raw_refresh)
    access_token = refreshed.get("access_token")
    if not access_token:
        raise TikTokAdsApiError("TikTok token refresh did not return an access token.")
    encrypted_access = encrypt_token(access_token)
    refresh = refreshed.get("refresh_token")
    encrypted_refresh = encrypt_token(refresh) if refresh else None
    expires_in = refreshed.get("expires_in")
    expires_at = (
        now + timedelta(seconds=int(expires_in)) if expires_in else None
    )
    previous_encrypted_refresh = connection.encrypted_refresh_token
    connection.encrypted_access_token = encrypted_access
    if encrypted_refresh:
        connection.encrypted_refresh_token = encrypted_refresh
    connection.access_token_expires_at = expires_at
    sibling_update = {
        TikTokAdsConnection.encrypted_access_token: encrypted_access,
        TikTokAdsConnection.access_token_expires_at: expires_at,
    }
    if encrypted_refresh:
        sibling_update[TikTokAdsConnection.encrypted_refresh_token] = encrypted_refresh

    if isolate_commit:
        from app.delivery.mutations import isolated_db_session

        with isolated_db_session(db) as iso:
            if iso is not None and getattr(connection, "user_id", None):
                iso.query(TikTokAdsConnection).filter(
                    TikTokAdsConnection.user_id == connection.user_id,
                    TikTokAdsConnection.encrypted_refresh_token == previous_encrypted_refresh,
                ).update(sibling_update, synchronize_session="fetch")
                iso.commit()
    else:
        if getattr(connection, "user_id", None):
            db.query(TikTokAdsConnection).filter(
                TikTokAdsConnection.user_id == connection.user_id,
                TikTokAdsConnection.encrypted_refresh_token == previous_encrypted_refresh,
            ).update(sibling_update, synchronize_session="fetch")
        db.commit()
    return access_token


MAX_REPORT_PAGES = 50


async def get_campaign_performance(access_token: str, advertiser_id: str, start_date: str, end_date: str) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while page <= MAX_REPORT_PAGES:
        data = await _get(
            "report/integrated/get/",
            {
                "advertiser_id": advertiser_id,
                "report_type": "BASIC",
                "data_level": "AUCTION_CAMPAIGN",
                "dimensions": json.dumps(["campaign_id"]),
                "metrics": json.dumps(["campaign_name", "spend", "impressions", "clicks", "conversion"]),
                "start_date": start_date,
                "end_date": end_date,
                "page": page,
                "page_size": 1000,
            },
            access_token,
        )
        batch = data.get("list", [])
        for entry in batch:
            if isinstance(entry, dict) and ("dimensions" in entry or "metrics" in entry):
                flat = {}
                if isinstance(entry.get("dimensions"), dict):
                    flat.update(entry["dimensions"])
                if isinstance(entry.get("metrics"), dict):
                    flat.update(entry["metrics"])
                rows.append(flat)
            else:
                rows.append(entry)
        page_info = data.get("page_info") or {}
        total_page = page_info.get("total_page")
        if not batch or not isinstance(total_page, int) or page >= total_page:
            break
        page += 1
    return rows


async def _get(path: str, params: dict, access_token: Optional[str] = None) -> dict:
    headers = {}
    if access_token:
        headers["Access-Token"] = access_token
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(_url(path), params=params, headers=headers)
    except httpx.HTTPError as exc:
        capture_exception(exc, "tiktok_ads_service._get")
        raise TikTokAdsApiError(
            f"TikTok Ads request failed due to network error: {exc}",
            retryable=True,
            uncertain=False,
        ) from exc
    try:
        body = _decode_tiktok_response(response)
    except ValueError as exc:
        capture_exception(exc, "tiktok_ads_service._get")
        raise TikTokAdsApiError(
            f"TikTok Ads returned an invalid response (HTTP {response.status_code}).",
            retryable=response.status_code >= 500,
            status_code=response.status_code,
        ) from exc
    if response.status_code >= 400 or body.get("code") not in (None, 0):
        message = body.get("message") or body.get("msg") or f"HTTP {response.status_code}"
        raise TikTokAdsApiError(
            f"TikTok Ads API request failed: {message}",
            retryable=response.status_code >= 500 or response.status_code == 429,
            status_code=response.status_code,
        )
    return body.get("data", body)


async def create_campaign(access_token: str, advertiser_id: str, name: str, budget: float) -> dict:
    return await _post("campaign/create/", {
        "advertiser_id": advertiser_id,
        "campaign_name": name,
        "objective_type": "PRODUCT_SALES",
        "budget_mode": "BUDGET_MODE_DAY",
        "budget": budget,
        "operation_status": "DISABLE",
    }, access_token)


async def get_campaign_info(access_token: str, advertiser_id: str, campaign_id: str) -> dict:
    data = await _get("campaign/get/", {
        "advertiser_id": advertiser_id,
        "filtering": json.dumps({"campaign_ids": [str(campaign_id)]}),
    }, access_token)
    rows = data.get("list") or []
    if not rows:
        raise TikTokAdsApiError(f"TikTok campaign {campaign_id} was not found.")
    row = rows[0]
    currency = row.get("currency")
    exponent = minor_exponent_for_currency(currency)
    scale = Decimal(10) ** exponent
    raw_budget = row.get("budget")
    budget_minor = None
    if raw_budget is not None and raw_budget != "":
        if isinstance(raw_budget, bool):
            raise TikTokAdsApiError("TikTok returned a malformed campaign budget.")
        try:
            dec = Decimal(str(raw_budget).strip())
            if not dec.is_finite() or dec < 0:
                raise InvalidOperation()
            scaled = dec * scale
            if scaled != scaled.to_integral_value():
                raise InvalidOperation()
            budget_minor = int(scaled)
        except InvalidOperation as exc:
            raise TikTokAdsApiError("TikTok returned a malformed campaign budget.") from exc
    return {
        "campaign_id": str(row.get("campaign_id") or campaign_id),
        "operation_status": row.get("operation_status"),
        "budget_mode": row.get("budget_mode"),
        "currency": currency,
        "minor_exponent": exponent,
        "daily_budget_minor": budget_minor,
    }


async def update_campaign_status(
    access_token: str,
    advertiser_id: str,
    campaign_id: str,
    operation_status: str,
) -> dict:
    return await _post("campaign/status/update/", {
        "advertiser_id": advertiser_id,
        "campaign_ids": [str(campaign_id)],
        "operation_status": operation_status,
    }, access_token)


async def update_campaign_budget(
    access_token: str,
    advertiser_id: str,
    campaign_id: str,
    daily_budget_minor: int,
    *,
    minor_exponent: int = 2,
) -> dict:
    scale = Decimal(10) ** minor_exponent
    quant = Decimal(1) if minor_exponent == 0 else (Decimal(1) / scale)
    major_amount = (Decimal(int(daily_budget_minor)) / scale).quantize(quant)
    return await _post("campaign/update/", {
        "advertiser_id": advertiser_id,
        "campaign_id": str(campaign_id),
        "budget": major_amount,
    }, access_token)
