"""Unit tests for Meta Custom Audience and Page/Account Instagram discovery."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from facebook_business.adobjects.iguser import IGUser
from facebook_business.exceptions import FacebookRequestError
from fastapi import HTTPException

from app.api.v1 import campaign_settings
from app.api.v1 import facebook as facebook_api
from app.delivery.budget import RequestDeferred
from app.delivery.cache import PartialResult
from app.delivery.errors import PostingError
from app.delivery.provider import DeliveryProvider
from app.services import facebook_service as fs_module
from app.services.facebook_service import FacebookService


def _meta_error(status=400, code=100, message="Meta error", is_transient=False):
    return FacebookRequestError(
        message=message,
        request_context={},
        http_status=status,
        http_headers={},
        body={"error": {"code": code, "message": message, "is_transient": is_transient}},
    )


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


def test_get_instagram_accounts_discovers_page_backed_instagram_without_user_token_400(
    monkeypatch,
):
    service = _make_service()
    page_api_sentinel = SimpleNamespace(_budget_account_id=None)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.fbid = fbid
            self.api = api

        def api_get(self, fields):
            if self.api is service.api and "access_token" in fields:
                return {
                    "id": "529080253625111",
                    "name": "Fire Pit Safety",
                    "access_token": "page-token-123",
                }
            return {"id": "529080253625111", "name": "Fire Pit Safety"}

        def get_instagram_accounts(self, fields, params):
            assert self.api is page_api_sentinel, "Must only call with Page Access Token"
            return []

        def get_page_backed_instagram_accounts(self, fields, params):
            assert self.api is page_api_sentinel, "Must only call with Page Access Token"
            return [{"id": "17841472317881648"}]

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_connected_instagram_accounts(self, fields, params):
            return []

        def get_instagram_accounts(self, fields, params):
            raise _meta_error(status=400, code=100, message="(#100) Unsupported get request")

    def fake_create_api(**kwargs):
        assert kwargs["access_token"] == "page-token-123"
        return page_api_sentinel

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr("app.delivery.budget.create_api", fake_create_api)

    accounts = service.get_instagram_accounts("act_123", page_id="529080253625111")
    assert accounts == [
        {
            "id": "17841472317881648",
            "username": "",
            "name": "Fire Pit Safety",
            "is_page_account": True,
            "is_page_backed": True,
        }
    ]


def test_get_instagram_accounts_caches_v3_even_when_legacy_account_edge_fails(monkeypatch):
    fake_engine = object()
    service = _make_service(engine=fake_engine)
    recorded = {}

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_connected_instagram_accounts(self, fields, params):
            return []

        def get_instagram_accounts(self, fields, params):
            raise _meta_error(status=400, code=100, message="(#100) Unsupported get request")

    def fake_cached_metadata(key, access_token, engine, load, force_refresh=False):
        recorded["key"] = key
        loaded = load()
        recorded["loaded"] = loaded
        return loaded

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr("app.delivery.cache.cached_metadata", fake_cached_metadata)

    result = service.get_instagram_accounts("act_123")
    assert result == []
    assert recorded["key"].startswith("instagram_accounts:v3:")
    assert isinstance(recorded["loaded"], list)


def test_create_creative_resolves_page_backed_instagram_account_by_default(monkeypatch):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_1"}
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.fbid = fbid
            self.api = api

        def api_get(self, fields):
            if self.api is service.api and "access_token" in fields:
                return {"access_token": "page-token-pbia"}
            return {}

        def get_page_backed_instagram_accounts(self, fields, params):
            assert self.api is page_api_sentinel
            return [{"id": "17841472317881648"}]

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(
        "app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel
    )

    service.create_creative(
        {
            "name": "Fire Pit Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert params["object_story_spec"]["instagram_user_id"] == "17841472317881648"
    assert "use_page_actor_override" not in params


def test_create_creative_creates_page_backed_instagram_account_when_missing(monkeypatch):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_2"}
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None)
    created_called = {"count": 0}

    class FakePage:
        def __init__(self, fbid, api=None):
            self.fbid = fbid
            self.api = api

        def api_get(self, fields):
            if self.api is service.api and "access_token" in fields:
                return {"access_token": "page-token-new"}
            return {}

        def get_page_backed_instagram_accounts(self, fields, params):
            return []

        def create_page_backed_instagram_account(self):
            created_called["count"] += 1
            return {"id": "17841499999999999"}

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(
        "app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel
    )

    service.create_creative(
        {
            "name": "New Page Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    assert created_called["count"] == 1
    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert params["object_story_spec"]["instagram_user_id"] == "17841499999999999"
    assert "use_page_actor_override" not in params


def test_create_creative_falls_back_to_page_actor_override_when_pbia_unavailable(
    monkeypatch,
):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_3"}
    service._get_account = Mock(return_value=fake_account)

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            raise _meta_error(status=400, code=10, message="(#10) Missing page token permission")

    monkeypatch.setattr(fs_module, "Page", FakePage)

    service.create_creative(
        {
            "name": "Fallback Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert "instagram_user_id" not in params["object_story_spec"]
    assert params["use_page_actor_override"] is True


def test_get_instagram_accounts_accepts_sdk_iguser_mapping_objects(monkeypatch):
    service = _make_service()
    sdk_ig = IGUser()
    sdk_ig["id"] = "17841400000000001"
    sdk_ig["username"] = "real_brand_ig"
    sdk_ig["name"] = "Real Brand"

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            return {
                "id": "555",
                "name": "Real Brand Page",
                "connected_instagram_account": sdk_ig,
            }

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_connected_instagram_accounts(self, fields, params):
            return []

        def get_instagram_accounts(self, fields, params):
            return []

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    accounts = service.get_instagram_accounts("act_123", page_id="555")
    assert accounts == [
        {
            "id": "17841400000000001",
            "username": "real_brand_ig",
            "name": "Real Brand",
            "is_page_account": True,
        }
    ]


def test_get_instagram_accounts_does_not_cache_on_transient_page_error(monkeypatch):
    fake_engine = object()
    service = _make_service(engine=fake_engine)
    recorded = {}

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            raise TimeoutError("Meta gateway timed out")

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_connected_instagram_accounts(self, fields, params):
            return []

        def get_instagram_accounts(self, fields, params):
            return []

    def fake_cached_metadata(key, access_token, engine, load, force_refresh=False):
        loaded = load()
        recorded["loaded"] = loaded
        return loaded.payload if isinstance(loaded, PartialResult) else loaded

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr("app.delivery.cache.cached_metadata", fake_cached_metadata)

    result = service.get_instagram_accounts("act_123", page_id="555")
    assert result == []
    assert isinstance(recorded["loaded"], PartialResult)


def test_get_instagram_accounts_preserves_is_page_backed_when_ad_account_returns_same_id(
    monkeypatch,
):
    service = _make_service()
    page_api_sentinel = SimpleNamespace(_budget_account_id=None)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            if self.api is service.api and "access_token" in fields:
                return {"id": "555", "name": "Fire Pit Safety", "access_token": "ptok"}
            return {"id": "555", "name": "Fire Pit Safety"}

        def get_instagram_accounts(self, fields, params):
            return []

        def get_page_backed_instagram_accounts(self, fields, params):
            return [{"id": "17841472317881648"}]

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_connected_instagram_accounts(self, fields, params):
            return [{"id": "17841472317881648", "username": ""}]

        def get_instagram_accounts(self, fields, params):
            return []

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr("app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel)

    accounts = service.get_instagram_accounts("act_123", page_id="555")
    assert accounts == [
        {
            "id": "17841472317881648",
            "username": "",
            "name": "Fire Pit Safety",
            "is_page_account": True,
            "is_page_backed": True,
        }
    ]


def test_delivery_provider_preserves_app_secret_and_lane_on_page_token_calls(monkeypatch):
    monkeypatch.setenv("FACEBOOK_APP_ID", "app-999")
    monkeypatch.setenv("FACEBOOK_APP_SECRET", "super-secret-proof-key")
    recorded = {}
    page_api_sentinel = SimpleNamespace(_budget_account_id=None, _budget_writes=0)

    def fake_create_api(**kwargs):
        if kwargs.get("access_token") == "page-tok-queue":
            recorded.update(kwargs)
            return page_api_sentinel
        api = SimpleNamespace(
            _budget_account_id=None,
            _budget_lane="posting",
            _budget_writes=0,
            _request_budget=None,
            _session=SimpleNamespace(
                app_id=kwargs.get("app_id"),
                app_secret=kwargs.get("app_secret"),
            ),
        )
        return api

    monkeypatch.setattr("app.delivery.provider.create_api", fake_create_api)
    monkeypatch.setattr("app.delivery.budget.create_api", fake_create_api)

    provider = DeliveryProvider(access_token="user-tok", ad_account_id="act_123")
    provider.api._budget_lane = "posting"
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_q1"}
    provider._get_account = Mock(return_value=fake_account)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            if self.api is provider.api:
                return {"access_token": "page-tok-queue"}
            return {}

        def get_page_backed_instagram_accounts(self, fields, params):
            return [{"id": "17841472317881648"}]

    monkeypatch.setattr(fs_module, "Page", FakePage)

    provider.create_creative(
        {
            "name": "Queued Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    assert provider.app_id == "app-999"
    assert provider.app_secret == "super-secret-proof-key"
    assert recorded["app_id"] == "app-999"
    assert recorded["app_secret"] == "super-secret-proof-key"
    assert recorded["lane"] == "posting"


def test_create_creative_skips_pbia_when_page_has_real_linked_ig(monkeypatch):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_linked"}
    service._get_account = Mock(return_value=fake_account)
    pbia_called = {"count": 0}

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            return {
                "access_token": "page-tok",
                "connected_instagram_account": {"id": "17841411111111111"},
            }

        def get_page_backed_instagram_accounts(self, fields, params):
            pbia_called["count"] += 1
            return [{"id": "17841422222222222"}]

        def create_page_backed_instagram_account(self):
            pbia_called["count"] += 1
            return {"id": "17841433333333333"}

    monkeypatch.setattr(fs_module, "Page", FakePage)

    service.create_creative(
        {
            "name": "Linked IG Page Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    assert pbia_called["count"] == 0
    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert "instagram_user_id" not in params["object_story_spec"]
    assert params["use_page_actor_override"] is True


def test_create_creative_retries_with_override_when_meta_rejects_auto_pbia(monkeypatch):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.side_effect = [
        _meta_error(status=400, code=100, message="Invalid instagram_user_id"),
        {"id": "creative_retried"},
    ]
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None, _budget_writes=0)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            return {"access_token": "ptok"} if self.api is service.api else {}

        def get_page_backed_instagram_accounts(self, fields, params):
            return [{"id": "17841472317881648"}]

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr("app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel)

    result = service.create_creative(
        {
            "name": "Retry Override Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    assert result == {"id": "creative_retried"}
    assert fake_account.create_ad_creative.call_count == 2
    second_params = fake_account.create_ad_creative.call_args_list[1].kwargs["params"]
    assert "instagram_user_id" not in second_params["object_story_spec"]
    assert second_params["use_page_actor_override"] is True


def test_create_creative_raises_retryable_posting_error_on_transient_pbia_failure(
    monkeypatch,
):
    service = _make_service()
    fake_account = Mock()
    service._get_account = Mock(return_value=fake_account)

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            raise TimeoutError("Meta timed out")

    monkeypatch.setattr(fs_module, "Page", FakePage)

    with pytest.raises(PostingError) as exc_info:
        service.create_creative(
            {
                "name": "Transient Failure Ad",
                "page_id": "529080253625111",
                "image_hash": "hash123",
                "primary_text": "Body",
                "headline": "Headline",
                "website_url": "https://example.com",
            },
            "act_123",
        )

    assert exc_info.value.safe_to_retry is True
    assert exc_info.value.automatic is True
    fake_account.create_ad_creative.assert_not_called()


def test_create_creative_recovers_pbia_on_concurrent_create_and_skips_fb_only(monkeypatch):
    service = _make_service()
    service.api._budget_writes = 0
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_conc"}
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None, _budget_writes=0)
    calls = {"get_pbia": 0}

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            return {"access_token": "ptok"} if self.api is service.api else {}

        def get_page_backed_instagram_accounts(self, fields, params):
            calls["get_pbia"] += 1
            if calls["get_pbia"] == 1:
                return []
            return [{"id": "17841488888888888"}]

        def create_page_backed_instagram_account(self):
            page_api_sentinel._budget_writes += 1
            raise _meta_error(status=400, code=100, message="Already created concurrently")

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr("app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel)

    service.create_creative(
        {
            "name": "Concurrent Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert params["object_story_spec"]["instagram_user_id"] == "17841488888888888"
    # PBIA creation must not poison the creative or page API write counters.
    assert service.api._budget_writes == 0
    assert page_api_sentinel._budget_writes == 0

    # Facebook-only placement skips PBIA lookup/creation altogether.
    calls["get_pbia"] = 0
    fake_account.create_ad_creative.reset_mock()
    service.create_creative(
        {
            "name": "FB Only Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
            "include_instagram_placements": False,
        },
        "act_123",
    )
    assert calls["get_pbia"] == 0
    fb_params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert "instagram_user_id" not in fb_params["object_story_spec"]
    assert "use_page_actor_override" not in fb_params


@pytest.mark.parametrize(
    ("status", "code"),
    [(400, 3), (403, 283), (403, 200), (401, 190)],
)
def test_create_creative_falls_back_on_meta_capability_and_403_codes(
    monkeypatch, status, code
):
    service = _make_service()
    fake_account = Mock()
    fake_account.create_ad_creative.return_value = {"id": "creative_perm"}
    service._get_account = Mock(return_value=fake_account)

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            raise _meta_error(status=status, code=code, message="Capability/permission error")

    monkeypatch.setattr(fs_module, "Page", FakePage)

    service.create_creative(
        {
            "name": "Perm Fallback Ad",
            "page_id": "529080253625111",
            "image_hash": "hash123",
            "primary_text": "Body",
            "headline": "Headline",
            "website_url": "https://example.com",
        },
        "act_123",
    )

    params = fake_account.create_ad_creative.call_args.kwargs["params"]
    assert "instagram_user_id" not in params["object_story_spec"]
    assert params["use_page_actor_override"] is True


def test_create_creative_does_not_retry_unrelated_code_100_and_resets_write_count_on_ig_retry(
    monkeypatch,
):
    service = _make_service()
    service.api._budget_writes = 1
    fake_account = Mock()
    fake_account.create_ad_creative.side_effect = _meta_error(
        status=400, code=100, message="Invalid website_url parameter"
    )
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None, _budget_writes=0)

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            return {"access_token": "ptok"} if self.api is service.api else {}

        def get_page_backed_instagram_accounts(self, fields, params):
            return [{"id": "17841472317881648"}]

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr("app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel)

    with pytest.raises(FacebookRequestError):
        service.create_creative(
            {
                "name": "Bad URL Ad",
                "page_id": "529080253625111",
                "image_hash": "hash123",
                "primary_text": "Body",
                "headline": "Headline",
                "website_url": "https://example.com",
            },
            "act_123",
        )
    assert fake_account.create_ad_creative.call_count == 1

    # Transient code-100 IG errors and generic actor errors must not trigger fallback retry.
    for non_retry_err in (
        _meta_error(status=400, code=100, message="Invalid instagram_user_id", is_transient=True),
        _meta_error(status=400, code=100, message="Invalid actor_id parameter"),
    ):
        fake_account.create_ad_creative.reset_mock()
        fake_account.create_ad_creative.side_effect = non_retry_err
        with pytest.raises(FacebookRequestError):
            service.create_creative(
                {
                    "name": "No Fallback Ad",
                    "page_id": "529080253625111",
                    "image_hash": "hash123",
                    "primary_text": "Body",
                    "headline": "Headline",
                    "website_url": "https://example.com",
                },
                "act_123",
            )
        assert fake_account.create_ad_creative.call_count == 1

    # On an IG-specific rejection followed by a deferral, write counter was rolled back.
    deferred = RequestDeferred(datetime.now(timezone.utc) + timedelta(seconds=30))
    fake_account.create_ad_creative.reset_mock()
    fake_account.create_ad_creative.side_effect = [
        _meta_error(status=400, code=100, message="Invalid instagram_user_id"),
        deferred,
    ]
    service.api._budget_writes = 1
    with pytest.raises(RequestDeferred):
        service.create_creative(
            {
                "name": "Deferred Fallback Ad",
                "page_id": "529080253625111",
                "image_hash": "hash123",
                "primary_text": "Body",
                "headline": "Headline",
                "website_url": "https://example.com",
            },
            "act_123",
        )
    assert service.api._budget_writes == 0


def test_create_creative_raises_retryable_error_when_concurrent_recovery_times_out(
    monkeypatch,
):
    service = _make_service()
    fake_account = Mock()
    service._get_account = Mock(return_value=fake_account)
    page_api_sentinel = SimpleNamespace(_budget_account_id=None, _budget_writes=0)
    calls = {"get_pbia": 0}

    class FakePage:
        def __init__(self, fbid, api=None):
            self.api = api

        def api_get(self, fields):
            return {"access_token": "ptok"} if self.api is service.api else {}

        def get_page_backed_instagram_accounts(self, fields, params):
            calls["get_pbia"] += 1
            if calls["get_pbia"] == 1:
                return []
            raise TimeoutError("Recovery lookup timed out")

        def create_page_backed_instagram_account(self):
            raise _meta_error(status=400, code=100, message="Already created concurrently")

    monkeypatch.setattr(fs_module, "Page", FakePage)
    monkeypatch.setattr("app.delivery.budget.create_api", lambda **kwargs: page_api_sentinel)

    with pytest.raises(PostingError) as exc_info:
        service.create_creative(
            {
                "name": "Recovery Timeout Ad",
                "page_id": "529080253625111",
                "image_hash": "hash123",
                "primary_text": "Body",
                "headline": "Headline",
                "website_url": "https://example.com",
            },
            "act_123",
        )
    assert exc_info.value.safe_to_retry is True
    fake_account.create_ad_creative.assert_not_called()


@pytest.mark.parametrize("code", [341, 80001, 80002])
def test_create_creative_treats_page_token_rate_limits_as_retryable_even_on_403(
    monkeypatch, code
):
    service = _make_service()
    fake_account = Mock()
    service._get_account = Mock(return_value=fake_account)

    class FakePage:
        def __init__(self, fbid, api=None):
            pass

        def api_get(self, fields):
            raise _meta_error(status=403, code=code, message="Page request limit reached")

    monkeypatch.setattr(fs_module, "Page", FakePage)

    with pytest.raises(PostingError) as exc_info:
        service.create_creative(
            {
                "name": "Page Throttled Ad",
                "page_id": "529080253625111",
                "image_hash": "hash123",
                "primary_text": "Body",
                "headline": "Headline",
                "website_url": "https://example.com",
            },
            "act_123",
        )
    assert exc_info.value.safe_to_retry is True
    assert exc_info.value.automatic is True
    fake_account.create_ad_creative.assert_not_called()
