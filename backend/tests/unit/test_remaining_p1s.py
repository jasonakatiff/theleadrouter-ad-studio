"""Regression tests for remaining 5 P1 integration fixes:
- P1-3: Google Ads atomic campaign create with contains_eu_political_advertising & explicitly_shared=False
- P1-4: TikTok OAuth without refresh_token + non-expiring token handling
- P1-5: TikTok campaign performance via GET report/integrated/get/ with pagination & flattening
- P1-6: Offloading blocking Google Ads, uploads, and brand scraper R2 calls off the event loop
- P1-9: Scheduled competitor searches timezone safety, no schedule-doubling loop, admin-only trigger
"""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.api.v1 import tiktok_ads as tiktok_api
from app.api.v1 import uploads as uploads_api
from app.core.oauth_state import create_oauth_state, get_oauth_state_cookie_name
from app.core.token_encryption import encrypt_token
from app.models import SavedSearch, TikTokAdsConnection, User
from app.services import google_ads_service
from app.services import tiktok_ads_service
from app.services.brand_scraper import BrandScraperService
from app.services.scheduler_service import SchedulerService


# --- P1-3 + P1-6 (Google Ads atomic mutate, EU political declaration, timeout, threadpool) ---


@pytest.mark.anyio
async def test_google_create_campaign_uses_single_atomic_mutate_with_eu_declaration_and_timeout(monkeypatch):
    recorded = {}

    class FakeObj:
        def __init__(self):
            self._children = {}

        def __getattr__(self, name):
            if name not in self._children:
                self._children[name] = FakeObj()
            return self._children[name]

    class FakeBudgetService:
        def campaign_budget_path(self, cid, bid):
            return f"customers/{cid}/campaignBudgets/{bid}"

    class FakeCampaignService:
        def campaign_path(self, cid, camp_id):
            return f"customers/{cid}/campaigns/{camp_id}"

    class FakeAdGroupService:
        def ad_group_path(self, cid, ag_id):
            return f"customers/{cid}/adGroups/{ag_id}"

    class FakeGoogleAdsService:
        def mutate(self, *, customer_id, mutate_operations, timeout=None):
            recorded["customer_id"] = customer_id
            recorded["ops"] = mutate_operations
            recorded["timeout"] = timeout
            return SimpleNamespace(
                mutate_operation_responses=[
                    SimpleNamespace(campaign_budget_result=SimpleNamespace(resource_name="customers/123/campaignBudgets/500")),
                    SimpleNamespace(campaign_result=SimpleNamespace(resource_name="customers/123/campaigns/777")),
                    SimpleNamespace(ad_group_result=SimpleNamespace(resource_name="customers/123/adGroups/888")),
                    SimpleNamespace(ad_group_criterion_result=SimpleNamespace(resource_name="customers/123/adGroupCriteria/999")),
                ]
            )

    class FakeClient:
        enums = SimpleNamespace(
            BudgetDeliveryMethodEnum=SimpleNamespace(STANDARD="STANDARD"),
            AdvertisingChannelTypeEnum=SimpleNamespace(SEARCH="SEARCH"),
            CampaignStatusEnum=SimpleNamespace(PAUSED="PAUSED"),
            EuPoliticalAdvertisingStatusEnum=SimpleNamespace(
                CONTAINS_EU_POLITICAL_ADVERTISING="CONTAINS_EU_POLITICAL_ADVERTISING",
                DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING="DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
            ),
            AdGroupStatusEnum=SimpleNamespace(PAUSED="PAUSED"),
            AdGroupTypeEnum=SimpleNamespace(SEARCH_STANDARD="SEARCH_STANDARD"),
            AdGroupCriterionStatusEnum=SimpleNamespace(ENABLED="ENABLED"),
            KeywordMatchTypeEnum=SimpleNamespace(BROAD="BROAD"),
        )

        def get_service(self, name):
            return {
                "GoogleAdsService": FakeGoogleAdsService(),
                "CampaignBudgetService": FakeBudgetService(),
                "CampaignService": FakeCampaignService(),
                "AdGroupService": FakeAdGroupService(),
            }[name]

        def get_type(self, name):
            assert name == "MutateOperation"
            return FakeObj()

    monkeypatch.setattr(google_ads_service, "_build_client", lambda refresh_token: FakeClient())

    result = await google_ads_service.create_campaign(
        refresh_token="rt",
        customer_id="123-456-7890",
        name="Search Launch",
        daily_budget_micros=50_000_000,
        keywords=["solar quotes"],
        contains_eu_political_advertising=False,
    )

    assert result == {"campaign_id": "777", "ad_group_id": "888", "status": "PAUSED"}
    assert recorded["customer_id"] == "1234567890"
    assert recorded["timeout"] == google_ads_service.GOOGLE_ADS_RPC_TIMEOUT
    # 1 budget + 1 campaign + 1 ad group + 1 keyword in a SINGLE atomic mutate call
    assert len(recorded["ops"]) == 4
    budget_create = recorded["ops"][0].campaign_budget_operation.create
    assert budget_create.explicitly_shared is False
    assert budget_create.resource_name == "customers/1234567890/campaignBudgets/-1"
    campaign_create = recorded["ops"][1].campaign_operation.create
    assert campaign_create.campaign_budget == "customers/1234567890/campaignBudgets/-1"
    assert campaign_create.contains_eu_political_advertising == "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"


# --- P1-4: TikTok OAuth accepts long-lived tokens without refresh_token ---


def test_tiktok_oauth_callback_succeeds_without_refresh_token(client, db_session, test_user, monkeypatch):
    monkeypatch.setattr("app.api.v1.tiktok_ads.settings.TIKTOK_ADS_APP_ID", "tt-app")
    monkeypatch.setattr("app.api.v1.tiktok_ads.settings.TIKTOK_ADS_APP_SECRET", "tt-secret")
    monkeypatch.setattr(
        tiktok_api,
        "exchange_code_for_tokens",
        AsyncMock(
            return_value={
                "access_token": "long-lived-tiktok-token",
                "advertiser_ids": ["700123456"],
            }
        ),
    )

    state = create_oauth_state(test_user.id, "tiktok-ads")
    client.cookies.set(get_oauth_state_cookie_name(), state)
    response = client.get(
        "/api/v1/tiktok-ads/oauth/callback",
        params={"auth_code": "abc123", "state": state},
        follow_redirects=False,
    )
    assert response.status_code == 307
    assert "/tiktok-ads?connected=1" in response.headers["location"]

    conn = (
        db_session.query(TikTokAdsConnection)
        .filter_by(user_id=test_user.id, advertiser_id="700123456")
        .one()
    )
    assert conn.is_active is True
    assert conn.access_token_expires_at is None
    assert conn.encrypted_refresh_token == ""


@pytest.mark.anyio
async def test_tiktok_get_valid_access_token_returns_long_lived_token_without_refresh(db_session, test_user, monkeypatch):
    monkeypatch.setattr("app.services.tiktok_ads_service.settings.TIKTOK_ADS_APP_ID", "tt-app")
    monkeypatch.setattr("app.services.tiktok_ads_service.settings.TIKTOK_ADS_APP_SECRET", "tt-secret")
    refresh_mock = AsyncMock(side_effect=AssertionError("Must not call refresh for non-expiring token"))
    monkeypatch.setattr(tiktok_ads_service, "refresh_access_token", refresh_mock)

    conn = TikTokAdsConnection(
        user_id=test_user.id,
        advertiser_id="700999",
        encrypted_refresh_token="",
        encrypted_access_token=encrypt_token("long-lived-tok"),
        access_token_expires_at=None,
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()

    token = await tiktok_ads_service.get_valid_access_token(db_session, conn)
    assert token == "long-lived-tok"
    refresh_mock.assert_not_called()

    # If an explicit expiry HAS passed and no refresh token exists, fail clearly
    conn.access_token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    with pytest.raises(tiktok_ads_service.TikTokAdsApiError, match="no refresh token"):
        await tiktok_ads_service.get_valid_access_token(db_session, conn)


# --- P1-5: TikTok campaign performance uses GET with pagination and flattens rows ---


@pytest.mark.anyio
async def test_tiktok_campaign_performance_uses_get_with_pagination_and_flattens(monkeypatch):
    seen_calls = []

    async def fake_get(path, params, access_token=None):
        seen_calls.append((path, dict(params), access_token))
        page = params["page"]
        if page == 1:
            return {
                "list": [
                    {
                        "dimensions": {"campaign_id": "101"},
                        "metrics": {
                            "campaign_name": "Camp One",
                            "spend": "12.50",
                            "impressions": "1000",
                            "clicks": "40",
                            "conversion": "3",
                        },
                    }
                ],
                "page_info": {"page": 1, "total_page": 2},
            }
        return {
            "list": [
                {
                    "dimensions": {"campaign_id": "102"},
                    "metrics": {
                        "campaign_name": "Camp Two",
                        "spend": "8.00",
                        "impressions": "500",
                        "clicks": "20",
                        "conversion": "1",
                    },
                }
            ],
            "page_info": {"page": 2, "total_page": 2},
        }

    monkeypatch.setattr(tiktok_ads_service, "_get", fake_get)
    monkeypatch.setattr(
        tiktok_ads_service,
        "_post",
        AsyncMock(side_effect=AssertionError("report/integrated/get must use GET, not POST")),
    )

    rows = await tiktok_ads_service.get_campaign_performance("tt-tok", "adv-1", "2026-12-01", "2026-12-24")
    assert len(seen_calls) == 2
    assert seen_calls[0][0] == "report/integrated/get/"
    assert json.loads(seen_calls[0][1]["dimensions"]) == ["campaign_id"]
    assert [row["campaign_id"] for row in rows] == ["101", "102"]
    assert rows[0]["campaign_name"] == "Camp One"
    assert rows[1]["spend"] == "8.00"


# --- P1-9: Scheduler handles aware timestamps without crashing and does not double schedules ---


@pytest.mark.anyio
async def test_scheduler_handles_tz_aware_last_run_and_does_not_double_schedules(db_session, monkeypatch):
    due_search = SavedSearch(
        query="solar leads",
        country="US",
        search_type="scheduled_daily",
        is_active=True,
        last_run=datetime.now(timezone.utc) - timedelta(hours=25),
    )
    not_due_search = SavedSearch(
        query="roofing leads",
        country="US",
        search_type="scheduled_daily",
        is_active=True,
        last_run=datetime.now(timezone.utc) - timedelta(hours=2),
    )
    db_session.add_all([due_search, not_due_search])
    db_session.commit()

    scheduler = SchedulerService(db_session)
    due = scheduler.get_due_searches()
    assert [s.id for s in due] == [due_search.id]

    recorded_requests = []

    async def fake_search_and_save(req):
        recorded_requests.append(req)
        snapshot = SavedSearch(
            query=req.query,
            country=req.country,
            search_type=req.search_type,
            is_active=True if req.search_type != "one_time" else None,
        )
        db_session.add(snapshot)
        db_session.commit()
        return snapshot

    monkeypatch.setattr(scheduler.research_service, "search_and_save", fake_search_and_save)

    await scheduler.run_scheduled_searches()

    assert len(recorded_requests) == 1
    assert recorded_requests[0].search_type == "one_time"

    active_scheduled = (
        db_session.query(SavedSearch)
        .filter(
            SavedSearch.search_type.in_(["scheduled_daily", "scheduled_weekly"]),
            SavedSearch.is_active == True,
        )
        .all()
    )
    # Count MUST remain 2 — no duplicate active schedules created
    assert len(active_scheduled) == 2
    assert scheduler.get_due_searches() == []


def test_run_scheduled_searches_route_requires_admin(client, db_session):
    from app.core.security import create_access_token, get_password_hash
    from app.models import Permission, Role

    write_perm = db_session.query(Permission).filter(Permission.name == "ads:write").first()
    if not write_perm:
        write_perm = Permission(name="ads:write", description="Write ads")
        db_session.add(write_perm)
        db_session.flush()

    buyer_role = db_session.query(Role).filter(Role.name == "buyer_sched_test").first()
    if not buyer_role:
        buyer_role = Role(name="buyer_sched_test", description="Non-admin with ads:write")
        buyer_role.permissions.append(write_perm)
        db_session.add(buyer_role)
        db_session.flush()

    buyer = User(
        email="buyer-sched-test@example.com",
        name="Buyer",
        hashed_password=get_password_hash("StrongPass123!"),
        is_active=True,
    )
    buyer.roles.append(buyer_role)
    db_session.add(buyer)
    db_session.commit()
    try:
        token = create_access_token(data={"sub": buyer.id})
        resp = client.post(
            "/api/v1/research/run-scheduled-searches",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403
    finally:
        db_session.delete(buyer)
        db_session.commit()


# --- P1-6: Blocking upload & brand_scraper R2 calls run via threadpool ---


@pytest.mark.anyio
async def test_uploads_and_brand_scraper_offload_r2_to_threadpool(monkeypatch):
    threadpool_calls = []

    async def spy_threadpool(func, *args, **kwargs):
        threadpool_calls.append(func.__name__)
        return func(*args, **kwargs)

    fake_s3 = Mock()
    monkeypatch.setattr(uploads_api, "run_in_threadpool", spy_threadpool)
    monkeypatch.setattr(uploads_api, "get_s3_client", lambda: fake_s3)
    monkeypatch.setattr(uploads_api.settings, "R2_BUCKET_NAME", "bucket")
    monkeypatch.setattr(uploads_api.settings, "R2_PUBLIC_URL", "https://cdn.example.com")

    url = await uploads_api.upload_to_r2(b"hello", "a.png", "image/png")
    assert url == "https://cdn.example.com/a.png"
    assert "_upload_to_r2_sync" in threadpool_calls

    from app.services import brand_scraper as bs_module

    monkeypatch.setattr(bs_module, "run_in_threadpool", spy_threadpool)
    monkeypatch.setattr(bs_module.settings, "R2_ACCOUNT_ID", "acc")
    monkeypatch.setattr(bs_module.settings, "R2_ACCESS_KEY_ID", "key")
    monkeypatch.setattr(bs_module.settings, "R2_SECRET_ACCESS_KEY", "sec")
    monkeypatch.setattr(bs_module.settings, "R2_PUBLIC_URL", "https://cdn.example.com")
    monkeypatch.setattr(BrandScraperService, "_upload_to_r2_sync", staticmethod(lambda c, f, ct: f"https://cdn.example.com/{f}"))

    scraper = BrandScraperService(db=None)
    bs_url = await scraper._upload_to_r2(b"img", "b.jpg", "image")
    assert bs_url == "https://cdn.example.com/b.jpg"
