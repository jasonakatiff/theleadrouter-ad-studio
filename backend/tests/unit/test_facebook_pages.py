"""Unit tests for Meta Facebook Page discovery across ad account, Business Manager, and user pages."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.delivery.budget import RequestDeferred
from app.services import facebook_service as fs_module
from app.services.facebook_service import FacebookService


def _make_service(monkeypatch, *, engine=None):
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


def test_get_pages_merges_account_business_and_user_pages_deduplicated_and_sorted(monkeypatch):
    service = _make_service(monkeypatch)

    class FakeAccount:
        def __init__(self, fbid, api=None):
            assert fbid == "act_123"
            assert api is service.api

        def get_promote_pages(self, fields, params):
            return [
                {"id": "10", "name": "Living Smart", "category": "Media"},
            ]

        def api_get(self, fields):
            return {"business": {"id": "biz_999", "name": "Main BM"}}

    class FakeBusiness:
        def __init__(self, fbid, api=None):
            assert fbid == "biz_999"
            assert api is service.api

        def get_owned_pages(self, fields, params):
            return [
                {"id": "10", "name": "Living Smart", "category": "Media"},  # duplicate
                {"id": "20", "name": "Apex Health", "category": "Health"},
            ]

        def get_client_pages(self, fields, params):
            return [
                {"id": "30", "name": "Client Brand", "category": "Legal"},
            ]

    class FakeUser:
        def __init__(self, fbid, api=None):
            assert fbid == "me"
            assert api is service.api

        def get_accounts(self, fields, params):
            return [
                {"id": "20", "name": "Apex Health", "category": "Health"},  # duplicate
                {"id": "40", "name": "zebra deals", "category": "Retail"},
            ]

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr(fs_module, "Business", FakeBusiness)
    monkeypatch.setattr(fs_module, "User", FakeUser)

    pages = service.get_pages("123")
    assert [p["id"] for p in pages] == ["20", "30", "10", "40"]
    assert [p["name"] for p in pages] == [
        "Apex Health",
        "Client Brand",
        "Living Smart",
        "zebra deals",
    ]


def test_get_pages_falls_back_gracefully_when_business_or_me_accounts_fail(monkeypatch):
    service = _make_service(monkeypatch)

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_promote_pages(self, fields, params):
            return [{"id": "10", "name": "Living Smart", "category": "Media"}]

        def api_get(self, fields):
            raise RuntimeError("No business_management scope")

    class FakeUser:
        def __init__(self, fbid, api=None):
            pass

        def get_accounts(self, fields, params):
            raise RuntimeError("System user cannot read /me/accounts")

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr(fs_module, "User", FakeUser)

    pages = service.get_pages("act_123")
    assert pages == [{"id": "10", "name": "Living Smart", "category": "Media"}]


def test_get_pages_raises_when_all_sources_fail(monkeypatch):
    service = _make_service(monkeypatch)

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_promote_pages(self, fields, params):
            raise RuntimeError("Meta auth expired")

        def api_get(self, fields):
            raise RuntimeError("Meta auth expired")

    class FakeUser:
        def __init__(self, fbid, api=None):
            pass

        def get_accounts(self, fields, params):
            raise RuntimeError("Meta auth expired")

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)
    monkeypatch.setattr(fs_module, "User", FakeUser)

    with pytest.raises(RuntimeError, match="Meta auth expired"):
        service.get_pages("act_123")


def test_get_pages_propagates_request_deferred(monkeypatch):
    service = _make_service(monkeypatch)

    class FakeAccount:
        def __init__(self, fbid, api=None):
            pass

        def get_promote_pages(self, fields, params):
            return [{"id": "10", "name": "Living Smart"}]

        def api_get(self, fields):
            raise RequestDeferred(datetime.now(timezone.utc) + timedelta(seconds=30))

    monkeypatch.setattr(fs_module, "AdAccount", FakeAccount)

    with pytest.raises(RequestDeferred):
        service.get_pages("act_123")


def test_get_pages_uses_cached_metadata_when_budget_engine_is_present(monkeypatch):
    fake_engine = object()
    service = _make_service(monkeypatch, engine=fake_engine)
    recorded = {}

    def fake_cached_metadata(key, access_token, engine, load, force_refresh=False):
        recorded["key"] = key
        recorded["access_token"] = access_token
        recorded["engine"] = engine
        recorded["force_refresh"] = force_refresh
        return [{"id": "99", "name": "Cached Page", "category": "Brand"}]

    monkeypatch.setattr("app.delivery.cache.cached_metadata", fake_cached_metadata)

    result = service.get_pages("123", force_refresh=True)
    assert result == [{"id": "99", "name": "Cached Page", "category": "Brand"}]
    assert recorded["key"].endswith(":act_123")
    assert recorded["engine"] is fake_engine
    assert recorded["force_refresh"] is True
