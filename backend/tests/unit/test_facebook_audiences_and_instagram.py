"""Unit tests for Meta Custom Audience and Page/Account Instagram discovery."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.api.v1 import campaign_settings
from app.api.v1 import facebook as facebook_api
from app.delivery.budget import RequestDeferred
from app.services import facebook_service as fs_module
from app.services.facebook_service import FacebookService


def _make_service(*, engine=None):
    fake_api = SimpleNamespace(_budget_account_id=None)
    if engine is not None:
        fake_api._request_budget = SimpleNamespace(engine=engine)

    service = FacebookService.__new__(FacebookService)
    service.access_token = "test-token"
    service.ad_account_id = "act_123"
    service.app_id = "app-id"
    service.app_secret = "app-secret"
    service.api = fake_api
    service.account = None
    return service


def test_get_custom_audiences_merges_primary_and_business_scoped_audiences(monkeypatch):
    service = _make_service()
    seen_calls = []

    class FakeAccount:
        def __init__(self, fbid, api=None):
            assert fbid == "act_123"
            assert api is service.api

        def get_custom_audiences(self, fields, params):
            seen_calls.append((tuple(fields), dict(params)))
            assert params.get("summary") is False
            assert params.get("limit") == 100
            if "business_id" in params:
                return [
                    {"id": "10", "name": "Buyers", "subtype": "CUSTOM"},
                    {"id": "20", "name": "Alpha Shared", "subtype": "LOOKALIKE"},
                ]
            return [{"id": "10", "name": "Buyers", "subtype": "CUSTOM"}]

        def api_get(self, fields):
            assert fields == ["business"]
            return {"business": {"id": "biz_77"}}

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    audiences = service.get_custom_audiences("123")
    assert audiences == [
        {"id": "20", "name": "Alpha Shared", "subtype": "LOOKALIKE"},
        {"id": "10", "name": "Buyers", "subtype": "CUSTOM"},
    ]
    assert len(seen_calls) == 2


def test_get_custom_audiences_falls_back_to_fetch_primary_audience_when_initial_empty(monkeypatch):
    service = _make_service()

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_custom_audiences(self, fields, params):
            if params.get("fetch_primary_audience"):
                return [{"id": "55", "name": "Primary List", "subtype": "CUSTOM"}]
            return []

        def api_get(self, fields):
            return {}

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    audiences = service.get_custom_audiences("act_123")
    assert audiences == [{"id": "55", "name": "Primary List", "subtype": "CUSTOM"}]


def test_get_custom_audiences_keeps_first_page_on_later_page_failure(monkeypatch):
    service = _make_service()

    def flaky_cursor():
        yield {"id": "1", "name": "Retargeting", "subtype": "WEBSITE"}
        raise RuntimeError("Meta gateway timeout on page 2")

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_custom_audiences(self, fields, params):
            return flaky_cursor()

        def api_get(self, fields):
            raise RuntimeError("No business scope")

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    audiences = service.get_custom_audiences("act_123")
    assert audiences == [{"id": "1", "name": "Retargeting", "subtype": "WEBSITE"}]


def test_get_custom_audiences_propagates_request_deferred(monkeypatch):
    service = _make_service()

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_custom_audiences(self, fields, params):
            raise RequestDeferred(datetime.now(timezone.utc) + timedelta(seconds=30))

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    with pytest.raises(RequestDeferred):
        service.get_custom_audiences("act_123")


def test_get_custom_audiences_uses_cached_metadata(monkeypatch):
    fake_engine = object()
    service = _make_service(engine=fake_engine)
    recorded = {}

    def fake_cached_metadata(key, access_token, engine, load, force_refresh=False):
        recorded["key"] = key
        recorded["force_refresh"] = force_refresh
        return [{"id": "77", "name": "Cached List", "subtype": "CUSTOM"}]

    monkeypatch.setattr("app.delivery.cache.cached_metadata", fake_cached_metadata)

    result = service.get_custom_audiences("123", force_refresh=True)
    assert result == [{"id": "77", "name": "Cached List", "subtype": "CUSTOM"}]
    assert recorded["key"].endswith(":act_123")
    assert recorded["force_refresh"] is True


def test_get_instagram_accounts_includes_selected_pages_own_ig_first(monkeypatch):
    service = _make_service()

    class FakePage:
        def __init__(self, fbid, api=None):
            assert fbid == "999"
            assert api is service.api

        def api_get(self, fields):
            if fields[0].startswith("connected_instagram_account"):
                return {
                    "connected_instagram_account": {
                        "id": "ig_page",
                        "username": "zebra_brand",
                        "name": "Zebra Brand",
                    }
                }
            if fields[0].startswith("instagram_business_account"):
                raise RuntimeError("Missing instagram_basic")
            return {}

        def get_instagram_accounts(self, fields, params):
            return []

    class FakeAccount:
        def __init__(self, fbid, api=None):
            assert fbid == "act_123"

        def get_instagram_accounts(self, fields, params):
            return [{"id": "ig_acct", "username": "alpha_shared"}]

        def get_connected_instagram_accounts(self, fields, params):
            return [
                {"id": "ig_acct", "username": "alpha_shared"},
                {"id": "ig_other", "username": "beta_partner"},
            ]

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    accounts = service.get_instagram_accounts("123", page_id="999")
    assert [row["id"] for row in accounts] == ["ig_page", "ig_acct", "ig_other"]
    assert accounts[0]["is_page_account"] is True
    assert accounts[0]["username"] == "zebra_brand"
    assert accounts[1]["is_page_account"] is False
    assert accounts[2]["is_page_account"] is False


def test_get_instagram_accounts_falls_back_to_page_access_token(monkeypatch):
    service = _make_service()
    page_api_sentinel = SimpleNamespace(_budget_account_id=None)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.fbid = fbid
            self.api = api

        def api_get(self, fields):
            if fields == ["access_token"]:
                return {"access_token": "page-secret-token"}
            if self.api is page_api_sentinel and fields[0].startswith("instagram_business_account"):
                return {
                    "instagram_business_account": {
                        "id": "ig_page_only",
                        "username": "my_page_ig",
                    }
                }
            return {}

        def get_instagram_accounts(self, fields, params):
            return []

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_instagram_accounts(self, fields, params):
            return []

        def get_connected_instagram_accounts(self, fields, params):
            return []

    def fake_create_api(**kwargs):
        assert kwargs["access_token"] == "page-secret-token"
        return page_api_sentinel

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr("app.delivery.budget.create_api", fake_create_api)

    accounts = service.get_instagram_accounts("act_123", page_id="555")
    assert accounts == [
        {
            "id": "ig_page_only",
            "username": "my_page_ig",
            "name": "my_page_ig",
            "is_page_account": True,
        }
    ]


def test_read_routes_convert_request_deferred_to_429_and_validate_page_id():
    service = Mock()
    deferred = RequestDeferred(datetime.now(timezone.utc) + timedelta(seconds=15))
    service.get_custom_audiences.side_effect = deferred
    service.get_instagram_accounts.side_effect = deferred

    with pytest.raises(HTTPException) as aud_exc:
        facebook_api.read_custom_audiences("act_123", service=service, current_user=Mock())
    assert aud_exc.value.status_code == 429

    with pytest.raises(HTTPException) as ig_exc:
        facebook_api.read_instagram_accounts("act_123", page_id="123", service=service, current_user=Mock())
    assert ig_exc.value.status_code == 429

    with pytest.raises(HTTPException) as bad_page:
        facebook_api.read_instagram_accounts("act_123", page_id="not-a-page", service=service, current_user=Mock())
    assert bad_page.value.status_code == 422


def test_preflight_passes_page_id_to_get_instagram_accounts(monkeypatch):
    service = Mock()
    service.get_account_details.return_value = {
        "id": "act_123",
        "name": "Test Account",
        "currency": "USD",
        "timezone_name": "UTC",
        "min_daily_budget": 100,
    }
    service.get_pages.return_value = [{"id": "111", "name": "My Page"}]
    service.get_instagram_accounts.return_value = [
        {"id": "888", "username": "my_page_ig", "is_page_account": True}
    ]
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: service)

    payload = campaign_settings.PreflightRequest(
        ad_account_id="act_123",
        campaignData={
            "name": "Test Campaign",
            "objective": "OUTCOME_SALES",
            "budgetType": "ABO",
            "isExisting": False,
        },
        adsetData={
            "id": "as1",
            "name": "Ad Set",
            "optimizationGoal": "OFFSITE_CONVERSIONS",
            "dailyBudget": "25",
            "bidStrategy": "LOWEST_COST_WITHOUT_CAP",
            "bidAmount": "",
            "targeting": {
                "geo_locations": {"countries": ["US"]},
                "ageMin": 18,
                "ageMax": 65,
                "publisher_platforms": ["facebook", "instagram"],
            },
            "advantageAudience": 0,
            "startTime": "2099-01-01T12:00",
            "pixelId": "px_1",
            "conversionEvent": "PURCHASE",
            "attributionSetting": "7d_click",
            "status": "PAUSED",
            "isExisting": False,
        },
        creativeData={
            "pageId": "111",
            "instagramId": "888",
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "",
            "cta": "LEARN_MORE",
            "creatives": [{"id": "c1", "name": "img1.png", "mediaType": "image"}],
            "headlines": ["Headline"],
            "bodies": ["Body"],
        },
        adsData=[
            {"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0},
        ],
    )

    result = campaign_settings.preflight(payload, db=Mock(), user=Mock())
    assert result["ads"][0]["name"] == "Ad 1"
    service.get_instagram_accounts.assert_called_once_with("act_123", page_id="111")
