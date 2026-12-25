"""Real PostgreSQL Row-Level Security isolation tests for the research slice."""

from __future__ import annotations

import os
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

from app.core.security import create_access_token, get_password_hash
from app.database import Base, get_db
from app.main import app
from app.services.scraper import FacebookAdsLibraryAPI
from app.slices.platform import (
    Permission,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)
from app.slices.research import (
    ApiUsageLog,
    BrandScrape,
    BrandScrapedAd,
    FacebookPage,
    KeywordBlacklist,
    PageBlacklist,
    SavedSearch,
    ScrapedAd,
    SearchLog,
    Vertical,
)
from app.slices.rls import ensure_rls_foundation

ALPHA_WS = "test-ws-alpha"
BETA_WS = "test-ws-beta"
OUTSIDER_WS = "test-ws-outsider"


def _isolated_engine():
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path.startswith(
        "/test_"
    ), "Research RLS tests require an isolated localhost test_* PostgreSQL database"
    return create_engine(url, pool_size=1, max_overflow=0)


@pytest.fixture
def research_rls_env():
    engine = _isolated_engine()
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        ensure_rls_foundation(conn)

    member_id = f"test-research-member-{uuid4()}"
    outsider_id = f"test-research-outsider-{uuid4()}"

    with SessionFactory() as seed_db:
        role = seed_db.query(Role).filter(Role.name == "test-research-admin").first()
        if role is None:
            role = Role(name="test-research-admin", description="Test research role")
            seed_db.add(role)
            seed_db.flush()
        for perm_name in ("brands:write", "ads:write", "ads:delete"):
            perm = seed_db.query(Permission).filter(Permission.name == perm_name).first()
            if perm is None:
                perm = Permission(name=perm_name, description=f"Test {perm_name}")
                seed_db.add(perm)
                seed_db.flush()
            if perm not in role.permissions:
                role.permissions.append(perm)
        seed_db.flush()

        for ws_id, ws_name in (
            (ALPHA_WS, "test-Research Alpha"),
            (BETA_WS, "test-Research Beta"),
            (OUTSIDER_WS, "test-Research Outsider"),
        ):
            if seed_db.get(Workspace, ws_id) is None:
                seed_db.add(Workspace(id=ws_id, name=ws_name, is_active=True))

        member_user = User(
            id=member_id,
            email=f"{member_id}@example.com",
            hashed_password=get_password_hash("test-password"),
            name="test-Research Member",
            is_active=True,
        )
        member_user.roles.append(role)

        outsider_user = User(
            id=outsider_id,
            email=f"{outsider_id}@example.com",
            hashed_password=get_password_hash("test-password"),
            name="test-Research Outsider",
            is_active=True,
        )
        outsider_user.roles.append(role)

        seed_db.add_all([member_user, outsider_user])
        seed_db.flush()

        for ws_id in (ALPHA_WS, BETA_WS):
            seed_db.add(
                WorkspaceMembership(
                    workspace_id=ws_id,
                    user_id=member_id,
                    role="admin",
                    is_active=True,
                    version=1,
                )
            )
        seed_db.commit()

    def override_get_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_get_db

    member_token = create_access_token({"sub": member_id})
    outsider_token = create_access_token({"sub": outsider_id})

    try:
        with TestClient(app) as test_client:
            yield {
                "client": test_client,
                "session_factory": SessionFactory,
                "alpha_headers": {
                    "Authorization": f"Bearer {member_token}",
                    "X-Workspace-ID": ALPHA_WS,
                },
                "beta_headers": {
                    "Authorization": f"Bearer {member_token}",
                    "X-Workspace-ID": BETA_WS,
                },
                "unjoined_headers": {
                    "Authorization": f"Bearer {member_token}",
                    "X-Workspace-ID": OUTSIDER_WS,
                },
                "outsider_alpha_headers": {
                    "Authorization": f"Bearer {outsider_token}",
                    "X-Workspace-ID": ALPHA_WS,
                },
            }
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_db] = previous_override
        else:
            app.dependency_overrides.pop(get_db, None)

        with SessionFactory() as cleanup_db:
            for ws_id in (ALPHA_WS, BETA_WS, OUTSIDER_WS):
                cleanup_db.query(BrandScrapedAd).filter(
                    BrandScrapedAd.workspace_id == ws_id
                ).delete()
                cleanup_db.query(BrandScrape).filter(
                    BrandScrape.workspace_id == ws_id
                ).delete()
                cleanup_db.query(ScrapedAd).filter(
                    ScrapedAd.workspace_id == ws_id
                ).delete()
                cleanup_db.query(SavedSearch).filter(
                    SavedSearch.workspace_id == ws_id
                ).delete()
                cleanup_db.query(FacebookPage).filter(
                    FacebookPage.workspace_id == ws_id
                ).delete()
                cleanup_db.query(PageBlacklist).filter(
                    PageBlacklist.workspace_id == ws_id
                ).delete()
                cleanup_db.query(KeywordBlacklist).filter(
                    KeywordBlacklist.workspace_id == ws_id
                ).delete()
                cleanup_db.query(ApiUsageLog).filter(
                    ApiUsageLog.workspace_id == ws_id
                ).delete()
                cleanup_db.query(SearchLog).filter(
                    SearchLog.workspace_id == ws_id
                ).delete()
                cleanup_db.query(Vertical).filter(
                    Vertical.workspace_id == ws_id
                ).delete()
                ws = cleanup_db.get(Workspace, ws_id)
                if ws is not None:
                    cleanup_db.delete(ws)
            for uid in (member_id, outsider_id):
                u = cleanup_db.get(User, uid)
                if u is not None:
                    cleanup_db.delete(u)
            cleanup_db.commit()
        engine.dispose()


def test_research_workspace_rls_isolates_verticals_blacklists_and_saved_searches(
    research_rls_env, monkeypatch
):
    from app.schemas.research import ScrapedAdCreate

    suffix = uuid4().hex[:8]
    page_title = f"test-Alpha Fitness Page {suffix}"

    async def fake_search_ads(
        self,
        query: str,
        limit: int = 10,
        country: str = "US",
        offset: int = 0,
        exclude_ids=None,
        negative_keywords=None,
    ):
        return [
            ScrapedAdCreate(
                brand_name=page_title,
                headline=f"test-Alpha Headline {suffix}",
                ad_copy="test-Strong return on ad spend for coaching programs",
                cta_text="Learn More",
                platform="facebook",
                external_id=f"test-ext-{suffix}",
                ad_link=f"https://www.facebook.com/ads/library/?id=test-{suffix}",
                platforms=["facebook", "instagram"],
                start_date="2026-12-01",
                media_type="image",
            )
        ]

    monkeypatch.setattr(FacebookAdsLibraryAPI, "search_ads", fake_search_ads)

    client: TestClient = research_rls_env["client"]
    alpha_headers = research_rls_env["alpha_headers"]
    beta_headers = research_rls_env["beta_headers"]

    # Create vertical, blacklists, and saved search in Alpha
    vert_res = client.post(
        "/api/v1/research/verticals",
        params={"name": f"test-Vertical-{suffix}", "description": "Alpha category"},
        headers=alpha_headers,
    )
    assert vert_res.status_code == 200, vert_res.text
    alpha_vertical_id = vert_res.json()["id"]

    bl_res = client.post(
        "/api/v1/research/blacklist",
        params={"page_name": f"test-BlockedPage-{suffix}", "reason": "Competitor"},
        headers=alpha_headers,
    )
    assert bl_res.status_code == 200, bl_res.text
    alpha_bl_id = bl_res.json()["id"]

    kw_res = client.post(
        "/api/v1/research/keyword-blacklist",
        params={"keyword": f"test-blockedkw-{suffix}", "reason": "Irrelevant"},
        headers=alpha_headers,
    )
    assert kw_res.status_code == 200, kw_res.text
    alpha_kw_id = kw_res.json()["id"]

    save_res = client.post(
        "/api/v1/research/search-and-save",
        headers=alpha_headers,
        json={
            "query": f"test-coaching-{suffix}",
            "platform": "facebook",
            "limit": 10,
            "country": "US",
            "offset": 0,
            "exclude_ids": [],
            "negative_keywords": [],
            "vertical_id": alpha_vertical_id,
            "search_type": "one_time",
            "schedule_config": None,
        },
    )
    assert save_res.status_code == 200, save_res.text
    alpha_search_id = save_res.json()["search_id"]
    assert save_res.json()["ads_count"] == 1

    # Alpha sees its own data
    assert len(client.get("/api/v1/research/verticals", headers=alpha_headers).json()) == 1
    assert len(client.get("/api/v1/research/blacklist", headers=alpha_headers).json()) == 1
    assert (
        len(client.get("/api/v1/research/keyword-blacklist", headers=alpha_headers).json())
        == 1
    )
    alpha_searches = client.get(
        "/api/v1/research/saved-searches", headers=alpha_headers
    ).json()
    assert len(alpha_searches) == 1
    assert alpha_searches[0]["id"] == alpha_search_id

    agg_alpha = client.get(
        f"/api/v1/research/verticals/{alpha_vertical_id}/aggregated-ads",
        headers=alpha_headers,
    ).json()
    assert len(agg_alpha) == 1
    alpha_page_id = agg_alpha[0]["page_id"]

    page_ads_alpha = client.get(
        f"/api/v1/research/verticals/{alpha_vertical_id}/pages/{alpha_page_id}/ads",
        headers=alpha_headers,
    ).json()
    assert len(page_ads_alpha) == 1

    # Beta sees empty lists and 404s on every Alpha research resource
    assert client.get("/api/v1/research/verticals", headers=beta_headers).json() == []
    assert client.get("/api/v1/research/blacklist", headers=beta_headers).json() == []
    assert (
        client.get("/api/v1/research/keyword-blacklist", headers=beta_headers).json()
        == []
    )
    assert (
        client.get("/api/v1/research/saved-searches", headers=beta_headers).json() == []
    )
    assert (
        client.get("/api/v1/research/facebook-pages", headers=beta_headers).json() == []
    )
    assert (
        client.get(
            f"/api/v1/research/verticals/{alpha_vertical_id}/aggregated-ads",
            headers=beta_headers,
        ).json()
        == []
    )
    assert (
        client.get(
            f"/api/v1/research/verticals/{alpha_vertical_id}/pages/{alpha_page_id}/ads",
            headers=beta_headers,
        ).json()
        == []
    )
    assert (
        client.get(
            f"/api/v1/research/saved-searches/{alpha_search_id}",
            headers=beta_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/research/saved-searches/{alpha_search_id}",
            headers=beta_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/research/blacklist/{alpha_bl_id}",
            headers=beta_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/research/keyword-blacklist/{alpha_kw_id}",
            headers=beta_headers,
        ).status_code
        == 404
    )


def test_research_non_member_workspace_returns_404(research_rls_env):
    client: TestClient = research_rls_env["client"]
    for headers in (
        research_rls_env["unjoined_headers"],
        research_rls_env["outsider_alpha_headers"],
    ):
        assert client.get("/api/v1/research/verticals", headers=headers).status_code == 404
        assert (
            client.get("/api/v1/research/saved-searches", headers=headers).status_code
            == 404
        )
        assert client.get("/api/v1/research/blacklist", headers=headers).status_code == 404
        assert (
            client.get(
                "/api/v1/research/keyword-blacklist", headers=headers
            ).status_code
            == 404
        )


def test_brand_scraper_and_scheduled_search_cron_preserve_workspace_id(
    research_rls_env, monkeypatch
):
    import asyncio
    from sqlalchemy import text
    import run_scheduled_searches
    from app.schemas.research import ScrapedAdCreate
    from app.services.brand_scraper import BrandScraperService
    from app.slices.rls import activate_workspace_rls

    suffix = uuid4().hex[:8]
    client: TestClient = research_rls_env["client"]
    session_factory = research_rls_env["session_factory"]
    alpha_headers = research_rls_env["alpha_headers"]
    beta_headers = research_rls_env["beta_headers"]
    default_headers = {"Authorization": alpha_headers["Authorization"]}

    async def fake_fetch_page_ads(self, page_id, limit=500, brand_name=None, page_url=None):
        return [
            {
                "id": f"test-bscrape-ad-{suffix}",
                "page_name": f"test-AlphaPage-{suffix}",
                "page_id": "123456",
                "ad_creative_link_titles": ["test-Scrape Headline"],
                "ad_creative_bodies": ["test-Scrape Body"],
                "publisher_platforms": ["facebook"],
                "ad_delivery_start_time": "2026-12-01",
            }
        ]

    async def fake_search_ads(
        self,
        query: str,
        limit: int = 10,
        country: str = "US",
        offset: int = 0,
        exclude_ids=None,
        negative_keywords=None,
    ):
        return [
            ScrapedAdCreate(
                brand_name=f"test-SchedPage-{suffix}",
                headline=f"test-SchedHeadline-{suffix}",
                ad_copy="test-Scheduled ad copy",
                cta_text="Sign Up",
                platform="facebook",
                external_id=f"test-sched-ext-{suffix}",
                ad_link=f"https://www.facebook.com/ads/library/?id=sched-{suffix}",
                platforms=["facebook"],
                start_date="2026-12-01",
                media_type="image",
            )
        ]

    monkeypatch.setattr(BrandScraperService, "_fetch_page_ads", fake_fetch_page_ads)
    monkeypatch.setattr(FacebookAdsLibraryAPI, "search_ads", fake_search_ads)

    with session_factory() as db:
        activate_workspace_rls(db, ALPHA_WS)
        scrape = BrandScrape(
            workspace_id=ALPHA_WS,
            brand_name=f"test-Brand-{suffix}",
            page_id="123456",
            page_url="https://www.facebook.com/ads/library/?view_all_page_id=123456",
            status="pending",
        )
        sched = SavedSearch(
            workspace_id=ALPHA_WS,
            query=f"test-sched-query-{suffix}",
            country="US",
            search_type="scheduled_daily",
            is_active=True,
            last_run=None,
        )
        db.add_all([scrape, sched])
        db.commit()
        db.refresh(scrape)
        scrape_id = scrape.id

        asyncio.run(BrandScraperService(db).scrape_brand(scrape))

    asyncio.run(run_scheduled_searches.run_all_workspace_scheduled_searches(session_factory))

    detail = client.get(f"/api/v1/research/brand-scrapes/{scrape_id}", headers=alpha_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["total_ads"] == 1
    assert len(detail.json()["ads"]) == 1

    assert client.get(f"/api/v1/research/brand-scrapes/{scrape_id}", headers=beta_headers).status_code == 404
    assert client.get(f"/api/v1/research/brand-scrapes/{scrape_id}", headers=default_headers).status_code == 404

    with session_factory() as check_db:
        default_scraped = check_db.execute(
            text("SELECT count(*) FROM brand_scraped_ads WHERE workspace_id = 'default' AND external_id = :eid"),
            {"eid": f"test-bscrape-ad-{suffix}"},
        ).scalar_one()
        default_sched = check_db.execute(
            text("SELECT count(*) FROM scraped_ads WHERE workspace_id = 'default' AND external_id = :eid"),
            {"eid": f"test-sched-ext-{suffix}"},
        ).scalar_one()
        alpha_sched = check_db.execute(
            text("SELECT count(*) FROM scraped_ads WHERE workspace_id = :ws AND external_id = :eid"),
            {"ws": ALPHA_WS, "eid": f"test-sched-ext-{suffix}"},
        ).scalar_one()
        assert default_scraped == 0
        assert default_sched == 0
        assert alpha_sched == 1
