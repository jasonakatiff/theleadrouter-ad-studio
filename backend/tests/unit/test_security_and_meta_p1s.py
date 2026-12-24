"""Regression tests for Security & Meta P1 integration review fixes."""

from datetime import datetime, timedelta, timezone
import secrets
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from facebook_business.exceptions import FacebookRequestError

from app.api.v1 import facebook as facebook_api
from app.api.v1 import overview as overview_api
from app.core.deps import _hash_api_key, require_api_key_scope
from app.delivery import config as delivery_config
from app.delivery.budget import RequestBudget, RequestDeferred
from app.delivery.models import ApiRequest, DeliverySync, StagedInsight
from app.delivery.queue import get_settings, utcnow
from app.delivery.sync import revive_failed_syncs_for_user
from app.models import ApiKey, User
from app.services import facebook_service as fs_module
from app.services import meta_ads_oauth
from app.services.brand_scraper import BrandScraperService
from app.services.campaign_validation import (
    CampaignValidationError,
    adset_params,
    campaign_params,
    money_to_minor,
)
from app.services.facebook_service import FacebookService
from app.services.scraper import FacebookAdsLibraryAPI


# --- P1-11: Ad Library scrapers must never put Meta tokens in query params or print them ---


@pytest.mark.anyio
async def test_scraper_sends_token_in_header_and_never_logs_token_on_error(monkeypatch, capsys):
    secret_token = "EAAB_SUPER_SECRET_META_TOKEN_12345"
    seen = {}

    async def fake_get(self, url, params=None, headers=None, **kwargs):
        seen["url"] = url
        seen["params"] = dict(params or {})
        seen["headers"] = dict(headers or {})
        req = httpx.Request("GET", url, params=params, headers=headers)
        return httpx.Response(403, request=req, json={"error": {"message": "Forbidden"}})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    api = FacebookAdsLibraryAPI()
    api.access_token = secret_token

    async def fake_fallback(*args, **kwargs):
        return []

    monkeypatch.setattr(api, "_fallback_search", fake_fallback)
    await api.search_ads("solar", limit=10, country="US")

    assert "access_token" not in seen["params"]
    assert seen["headers"].get("Authorization") == f"Bearer {secret_token}"
    captured = capsys.readouterr().out
    assert secret_token not in captured
    assert "HTTP 403" in captured


@pytest.mark.anyio
async def test_brand_scraper_sends_token_in_header_and_never_logs_token_on_error(monkeypatch, capsys):
    secret_token = "EAAB_BRAND_SECRET_TOKEN_98765"
    seen = {}

    async def fake_get(self, url, params=None, headers=None, **kwargs):
        seen["params"] = dict(params or {})
        seen["headers"] = dict(headers or {})
        req = httpx.Request("GET", url, params=params, headers=headers)
        return httpx.Response(400, request=req, json={"error": {"message": "Bad request"}})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    service = BrandScraperService(db=None)
    service.access_token = secret_token

    async def fake_playwright(*args, **kwargs):
        return []

    monkeypatch.setattr(service, "_playwright_scrape_ads", fake_playwright)
    await service._fetch_page_ads("123456789", limit=5)

    assert "access_token" not in seen["params"]
    assert seen["headers"].get("Authorization") == f"Bearer {secret_token}"
    captured = capsys.readouterr().out
    assert secret_token not in captured
    assert "HTTP 400" in captured


# --- P1-12: Bot API keys must reject expired keys and deactivated owners ---


def test_bot_api_key_rejects_expired_and_inactive_owner(db_session, test_user):
    app = FastAPI()

    @app.get("/bot-read")
    def bot_read(key: ApiKey = Depends(require_api_key_scope("ads:read"))):
        return {"ok": True}

    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    expired_raw = "ads_studio_exp_" + secrets.token_urlsafe(16)
    db_session.add(
        ApiKey(
            name="expired",
            key_hash=_hash_api_key(expired_raw),
            scopes=["ads:read"],
            created_by_user_id=test_user.id,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
    )

    inactive_user = User(
        email="deactivated@example.com",
        name="Inactive",
        hashed_password="x",
        is_active=False,
    )
    db_session.add(inactive_user)
    db_session.flush()
    inactive_raw = "ads_studio_inact_" + secrets.token_urlsafe(16)
    db_session.add(
        ApiKey(
            name="inactive-owner",
            key_hash=_hash_api_key(inactive_raw),
            scopes=["ads:read"],
            created_by_user_id=inactive_user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
    )

    valid_raw = "ads_studio_ok_" + secrets.token_urlsafe(16)
    db_session.add(
        ApiKey(
            name="active-owner",
            key_hash=_hash_api_key(valid_raw),
            scopes=["ads:read"],
            created_by_user_id=test_user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
    )
    db_session.commit()

    assert client.get("/bot-read", headers={"Authorization": f"Bearer {expired_raw}"}).status_code == 401
    assert client.get("/bot-read", headers={"Authorization": f"Bearer {inactive_raw}"}).status_code == 401
    assert client.get("/bot-read", headers={"Authorization": f"Bearer {valid_raw}"}).status_code == 200


# --- P1-1: Zero-decimal currencies (JPY, KRW, etc.) must not be multiplied by 100 ---


def test_zero_decimal_currencies_use_offset_1():
    assert money_to_minor("1000", currency="JPY") == 1000
    assert money_to_minor("50000", currency="krw") == 50000
    assert money_to_minor("19.99", currency="USD") == 1999

    with pytest.raises(CampaignValidationError, match="whole-number"):
        money_to_minor("1000.5", currency="JPY")

    cbo = campaign_params(
        {"name": "JP Camp", "objective": "OUTCOME_SALES", "budgetType": "CBO", "dailyBudget": "1000"},
        currency="JPY",
    )
    assert cbo["daily_budget"] == 1000

    adset = adset_params(
        {
            "name": "JP AdSet",
            "optimizationGoal": "LINK_CLICKS",
            "budgetType": "ABO",
            "dailyBudget": "2500",
            "bidStrategy": "COST_CAP",
            "bidAmount": "300",
            "targeting": {"geo_locations": {"countries": ["JP"]}},
        },
        timezone_name="Asia/Tokyo",
        currency="JPY",
    )
    assert adset["daily_budget"] == 2500
    assert adset["bid_amount"] == 300


# --- P1-2: Definite Meta 4xx rejections map to HTTP 400 instead of 500 ---


def test_meta_4xx_error_maps_to_http_400_while_5xx_does_not():
    err_400 = FacebookRequestError(
        message="Invalid parameter",
        request_context={},
        http_status=400,
        http_headers={},
        body={"error": {"message": "Budget too low", "error_user_msg": "Daily budget must be at least $1.00"}},
    )
    with pytest.raises(HTTPException) as exc_info:
        facebook_api._raise_if_meta_client_error(err_400)
    assert exc_info.value.status_code == 400
    assert "Daily budget must be at least $1.00" in exc_info.value.detail

    err_500 = FacebookRequestError(
        message="Server error",
        request_context={},
        http_status=500,
        http_headers={},
        body={"error": {"message": "Internal error"}},
    )
    # 5xx must not be downgraded to 400 because write outcome is uncertain
    facebook_api._raise_if_meta_client_error(err_500)


# --- P1-10: Unified Graph API version across OAuth, delivery config, and scrapers ---


def test_graph_version_is_unified_across_meta_clients():
    assert delivery_config.GRAPH_VERSION != "v24.0"
    assert meta_ads_oauth.META_API_VERSION == delivery_config.GRAPH_VERSION
    assert f"/{delivery_config.GRAPH_VERSION}/ads_archive" in FacebookAdsLibraryAPI().base_url
    assert f"/{delivery_config.GRAPH_VERSION}/ads_archive" in BrandScraperService(db=None).base_url


# --- P1-13: Reconnecting Meta revives failed syncs, and owners can restart their own sync ---


def test_revive_failed_syncs_for_user_resets_failed_rows_and_clears_staging(db_session, test_user):
    sync_failed = DeliverySync(
        owner_id=test_user.id,
        account_id="act_123",
        kind="performance",
        status="failed",
        failures=5,
        error_message="Token expired",
        report_state={"job": "stale"},
        next_run_at=utcnow() + timedelta(hours=6),
    )
    sync_other = DeliverySync(
        owner_id=test_user.id,
        account_id="act_999",
        kind="status",
        status="failed",
        failures=3,
        next_run_at=utcnow() + timedelta(hours=6),
    )
    db_session.add_all([sync_failed, sync_other])
    db_session.flush()
    db_session.add(
        StagedInsight(
            sync_id=sync_failed.id,
            ad_id="999",
            report_date=utcnow().date(),
            payload={"spend": "0"},
        )
    )
    db_session.commit()

    revived = revive_failed_syncs_for_user(db_session, test_user.id, ["123"])
    db_session.commit()

    assert revived == 1
    db_session.refresh(sync_failed)
    db_session.refresh(sync_other)
    assert sync_failed.status == "idle"
    assert sync_failed.failures == 0
    assert sync_failed.error_message is None
    assert sync_failed.report_state is None
    assert db_session.query(StagedInsight).filter_by(sync_id=sync_failed.id).count() == 0
    assert sync_other.status == "failed"


# --- P1-7: Meta Overview uses single account-level campaign insights query ---


def test_overview_uses_single_account_level_insights_call(monkeypatch):
    service = FacebookService.__new__(FacebookService)
    service.access_token = "tok"
    service.ad_account_id = "act_123"
    service.api = SimpleNamespace(_budget_account_id=None)
    service.account = None

    insights_calls = []

    class FakeAccount:
        def __init__(self, fbid, api=None):
            assert fbid == "act_123"

        def get_insights(self, fields, params):
            insights_calls.append((fields, params))
            return [
                {
                    "campaign_id": "111",
                    "campaign_name": "Scale Camp",
                    "spend": "42.50",
                    "impressions": "1000",
                    "clicks": "50",
                    "actions": [{"action_type": "lead", "value": "5"}],
                }
            ]

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr(overview_api, "resolve_facebook_service", lambda db, uid: service)

    rows = overview_api._fetch_meta_rows(Mock(), "user-1", None, "last_7d")
    assert len(insights_calls) == 1
    assert insights_calls[0][1]["level"] == "campaign"
    assert rows == [
        {
            "platform": "meta",
            "campaign_name": "Scale Camp",
            "spend": 42.5,
            "impressions": 1000,
            "clicks": 50,
            "conversions": 5.0,
            "cpa": 8.5,
        }
    ]


# --- P1-8: Concurrency deferral uses short retry hint and interactive requests wait briefly ---


def test_concurrency_deferral_uses_short_retry_and_interactive_wait_recovers(db_session):
    engine = db_session.get_bind()
    settings = get_settings(db_session)
    previous_concurrency = settings.api_max_concurrency
    settings.api_max_concurrency = 1
    db_session.commit()

    budget = RequestBudget(engine)
    ticket = budget.reserve("act_123", "import")
    try:
        with pytest.raises(RequestDeferred) as deferred:
            budget.reserve("act_456", "interactive")
        assert deferred.value.reason == "concurrency"
        wait_seconds = (deferred.value.until - utcnow()).total_seconds()
        assert 0 < wait_seconds <= delivery_config.CONCURRENCY_RETRY_SECONDS + 1

        def release_soon():
            time.sleep(0.25)
            RequestBudget(engine).finish(ticket)

        thread = threading.Thread(target=release_soon)
        thread.start()
        acquired = budget.reserve_with_wait("act_456", "interactive")
        thread.join()
        budget.finish(acquired)
        ticket = None
    finally:
        if ticket is not None:
            budget.finish(ticket)
        db_session.query(ApiRequest).delete()
        get_settings(db_session).api_max_concurrency = previous_concurrency
        db_session.commit()
