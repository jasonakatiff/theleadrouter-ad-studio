"""Real-Postgres RLS and HTTP isolation tests for the analytics slice."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

from app.core.rate_limit import limiter
from app.core.security import get_password_hash
from app.database import Base, get_db
from app.main import app

limiter.enabled = False
from app.models import (
    FacebookCampaign,
    GoogleAdsConnection,
    Permission,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)
from app.slices.analytics import (
    AnalyticsAccount,
    AnalyticsAd,
    AnalyticsInsight,
    AnalyticsSource,
    analytics_router,
    bot_router,
    dashboard_router,
    overview_router,
)
from app.slices.rls import activate_workspace_rls, audit_database_rls, ensure_rls_foundation


def _require_isolated_engine():
    db_url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(db_url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path.startswith("/test_")
    return create_engine(db_url, pool_size=2, max_overflow=2)


@pytest.fixture
def analytics_rls_env():
    engine = _require_isolated_engine()
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)
        findings = audit_database_rls(
            conn,
            (
                "analytics_sources",
                "analytics_accounts",
                "analytics_ads",
                "analytics_insights",
                "analytics_staged_rows",
                "analytics_audit",
            ),
        )
        assert findings == [], findings

    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    suffix = uuid4().hex[:8]
    ws_alpha = f"test-ws-alpha-{suffix}"
    ws_beta = f"test-ws-beta-{suffix}"
    email = f"test-analytics-{suffix}@example.com"

    with session_factory() as db:
        perm = db.query(Permission).filter(Permission.name == "campaigns:write").first()
        if not perm:
            perm = Permission(name="campaigns:write", description="campaigns:write")
            db.add(perm)
            db.flush()

        role = db.query(Role).filter(Role.name == "admin").first()
        if not role:
            role = Role(name="admin", description="Admin")
            db.add(role)
            db.flush()
        if perm not in role.permissions:
            role.permissions.append(perm)

        user = User(
            id=f"test-analytics-user-{suffix}",
            email=email,
            hashed_password=get_password_hash("test-password-123"),
            name="test-analytics-operator",
            is_active=True,
            roles=[role],
        )
        db.add(user)
        for ws_id in (ws_alpha, ws_beta):
            db.add(
                Workspace(
                    id=ws_id,
                    name=ws_id,
                    is_active=True,
                )
            )
        db.flush()
        for ws_id in (ws_alpha, ws_beta):
            db.add(
                WorkspaceMembership(
                    workspace_id=ws_id,
                    user_id=user.id,
                    role="admin",
                    is_active=True,
                )
            )
        db.commit()
        user_id = user.id

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login/json",
            json={"email": email, "password": "test-password-123"},
        )
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        yield {
            "client": client,
            "session_factory": session_factory,
            "user_id": user_id,
            "ws_alpha": ws_alpha,
            "ws_beta": ws_beta,
            "alpha_headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws_alpha},
            "beta_headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws_beta},
            "suffix": suffix,
        }

    app.dependency_overrides.pop(get_db, None)
    with engine.begin() as conn:
        for table in (
            "analytics_insights",
            "analytics_staged_rows",
            "analytics_ads",
            "analytics_accounts",
            "analytics_sources",
            "analytics_audit",
            "google_ads_connections",
            "facebook_campaigns",
        ):
            conn.execute(text(f'DELETE FROM "{table}" WHERE workspace_id IN (:a, :b)'), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM analytics_settings WHERE key = 'google'"))
        conn.execute(text("DELETE FROM workspace_memberships WHERE workspace_id IN (:a, :b)"), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM workspaces WHERE id IN (:a, :b)"), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM refresh_tokens WHERE user_id = :uid"), {"uid": user_id})
        conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
    engine.dispose()


def test_analytics_http_and_postgres_rls_isolate_workspaces(analytics_rls_env):
    assert analytics_router is not None
    assert overview_router is not None
    assert dashboard_router is not None
    assert bot_router is not None

    client = analytics_rls_env["client"]
    alpha_headers = analytics_rls_env["alpha_headers"]
    beta_headers = analytics_rls_env["beta_headers"]
    ws_alpha = analytics_rls_env["ws_alpha"]
    ws_beta = analytics_rls_env["ws_beta"]
    user_id = analytics_rls_env["user_id"]
    suffix = analytics_rls_env["suffix"]
    session_factory = analytics_rls_env["session_factory"]

    now = datetime.now(timezone.utc)
    yesterday = (now - timedelta(days=1)).date()

    with session_factory() as db:
        activate_workspace_rls(db, ws_alpha)
        conn = GoogleAdsConnection(
            id=f"test-gconn-{suffix}",
            workspace_id=ws_alpha,
            user_id=user_id,
            customer_id="999888777",
            account_name="test-alpha-google",
            encrypted_refresh_token="test-encrypted-token",
            is_active=True,
        )
        db.add(conn)
        db.flush()
        source = AnalyticsSource(
            id=f"test-src-{suffix}",
            workspace_id=ws_alpha,
            platform="google",
            owner_id=user_id,
            google_connection_id=conn.id,
            enabled=True,
        )
        db.add(source)
        db.flush()
        account = AnalyticsAccount(
            id=f"test-acct-{suffix}",
            workspace_id=ws_alpha,
            source_id=source.id,
            external_id="999888777",
            name="test-alpha-account",
            currency="USD",
            timezone="UTC",
        )
        db.add(account)
        db.flush()
        ad = AnalyticsAd(
            id=f"test-ad-{suffix}",
            workspace_id=ws_alpha,
            account_id=account.id,
            external_key="test-ext-key",
            external_id="555444",
            name="test-alpha-ad",
            dimensions={"group_id": "111"},
            imported_at=now,
        )
        db.add(ad)
        db.flush()
        db.add(
            AnalyticsInsight(
                id=f"test-insight-{suffix}",
                workspace_id=ws_alpha,
                ad_id=ad.id,
                report_date=yesterday,
                dataset="google:primary_conversions:interaction_date:v1",
                currency="USD",
                timezone="UTC",
                dimensions={"group_id": "111"},
                impressions=Decimal("100"),
                clicks=Decimal("8"),
                spend=Decimal("12.340000"),
                conversions=Decimal("2"),
                conversion_value=Decimal("50"),
                imported_at=now,
            )
        )
        db.add(
            FacebookCampaign(
                id=f"test-dash-camp-{suffix}",
                workspace_id=ws_alpha,
                name="test-alpha-dash-campaign",
                objective="OUTCOME_LEADS",
                budget_type="ABO",
                status="PAUSED",
            )
        )
        db.commit()
        source_id = source.id
        account_id = account.id
        ad_id = ad.id

    # Alpha sees its analytics sources, accounts, ads, report rows, and dashboard campaign count
    assert client.get("/api/v1/analytics/sources", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/analytics/accounts", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/analytics/ads", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/analytics/report", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/dashboard/stats", headers=alpha_headers).json()["campaigns_count"] == 1

    # Beta sees zero across all analytics and dashboard surfaces and cannot mutate Alpha entities
    assert client.get("/api/v1/analytics/sources", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/analytics/accounts?all_users=true", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/analytics/ads?all_users=true", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/analytics/report?all_users=true", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/analytics/report-accounts?all_users=true", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/dashboard/stats", headers=beta_headers).json()["campaigns_count"] == 0
    assert (
        client.patch(
            f"/api/v1/analytics/sources/{source_id}",
            headers=beta_headers,
            json={"enabled": False},
        ).status_code
        == 404
    )
    assert client.post(f"/api/v1/analytics/accounts/{account_id}/sync", headers=beta_headers).status_code == 404
    assert (
        client.put(
            f"/api/v1/analytics/ads/{ad_id}/creative",
            headers=beta_headers,
            json={"creative_asset_id": None, "expected_revision": 0},
        ).status_code
        == 404
    )

    # Raw SQL under PostgreSQL RLS in Workspace Beta sees 0 rows and rejects forged inserts
    with session_factory() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        for tbl in ("analytics_sources", "analytics_accounts", "analytics_ads", "analytics_insights"):
            rows = db_beta.execute(text(f'SELECT id FROM "{tbl}"')).fetchall()
            assert rows == [], f"Expected 0 rows in {tbl} for beta, got {rows}"

        upd = db_beta.execute(
            text("UPDATE analytics_sources SET enabled = false WHERE id = :sid"),
            {"sid": source_id},
        )
        assert upd.rowcount == 0

        with pytest.raises(DBAPIError):
            db_beta.execute(
                text(
                    "INSERT INTO analytics_audit (id, workspace_id, subject_id, action, details) "
                    "VALUES (:aid, :ws, 'spoof', 'spoof', '{}')"
                ),
                {"aid": f"test-spoof-{suffix}", "ws": ws_alpha},
            )
        db_beta.rollback()


def test_analytics_worker_propagates_workspace_id_across_discovery_and_import(analytics_rls_env):
    from unittest.mock import MagicMock
    from app.analytics.models import AnalyticsSettings
    from app.analytics.schemas import SourceConfig
    from app.analytics.sync import analytics_tick

    client = analytics_rls_env["client"]
    alpha_headers = analytics_rls_env["alpha_headers"]
    beta_headers = analytics_rls_env["beta_headers"]
    default_headers = {"Authorization": alpha_headers["Authorization"]}
    ws_alpha = analytics_rls_env["ws_alpha"]
    user_id = analytics_rls_env["user_id"]
    suffix = analytics_rls_env["suffix"]
    session_factory = analytics_rls_env["session_factory"]
    engine = session_factory.kw["bind"]

    yesterday_str = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()

    with session_factory() as db:
        existing_cfg = db.get(AnalyticsSettings, "google")
        if existing_cfg is None:
            db.add(AnalyticsSettings(key="google", values=SourceConfig(reconcile_days=2).model_dump()))
        else:
            existing_cfg.values = SourceConfig(reconcile_days=2).model_dump()
        activate_workspace_rls(db, ws_alpha)
        gconn = GoogleAdsConnection(
            id=f"test-wkr-gconn-{suffix}",
            workspace_id=ws_alpha,
            user_id=user_id,
            customer_id="888777666",
            account_name="test-alpha-wkr-google",
            encrypted_refresh_token="test-encrypted-token",
            is_active=True,
        )
        db.add(gconn)
        db.flush()
        src = AnalyticsSource(
            id=f"test-wkr-src-{suffix}",
            workspace_id=ws_alpha,
            platform="google",
            owner_id=user_id,
            google_connection_id=gconn.id,
            enabled=True,
        )
        db.add(src)
        db.commit()

    provider = MagicMock()
    provider.discover.return_value = (
        [{"external_id": "888777666", "name": "test-discovered-acct", "currency": "USD", "timezone": "UTC"}],
        None,
    )
    provider.page.return_value = (
        [
            {
                "external_key": "test-remote-ad-777",
                "external_id": "ad_777",
                "name": "test-worker-imported-ad",
                "account_id": "888777666",
                "report_date": yesterday_str,
                "dataset": "google:primary_conversions:interaction_date:v1",
                "currency": "USD",
                "timezone": "UTC",
                "dimensions": {"campaign_id": "c_1", "group_id": "g_1", "objective": "SEARCH"},
                "impressions": "120",
                "clicks": "9",
                "spend": "4.50",
                "conversions": "1",
                "conversion_value": "25.00",
            }
        ],
        None,
    )

    # Tick 1 discovers account; Tick 2 imports single 2-day chunk and promotes insights
    analytics_tick(engine, lambda *_args: provider)
    analytics_tick(engine, lambda *_args: provider)

    assert client.get("/api/v1/analytics/accounts", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/analytics/ads", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/analytics/report", headers=alpha_headers).json()["pagination"]["total"] == 1

    assert client.get("/api/v1/analytics/accounts", headers=beta_headers).json()["data"] == []
    assert client.get("/api/v1/analytics/accounts", headers=default_headers).json()["data"] == []

    with engine.connect() as conn:
        for tbl in ("analytics_accounts", "analytics_ads", "analytics_insights"):
            default_leaks = conn.execute(
                text(f'SELECT count(*) FROM "{tbl}" WHERE workspace_id = \'default\'')
            ).scalar_one()
            alpha_rows = conn.execute(
                text(f'SELECT count(*) FROM "{tbl}" WHERE workspace_id = :ws'),
                {"ws": ws_alpha},
            ).scalar_one()
            assert default_leaks == 0, f"{tbl} leaked {default_leaks} worker rows into default workspace"
            assert alpha_rows == 1, f"{tbl} missing worker row in {ws_alpha}"


def test_overview_and_bot_overview_isolate_connections_by_workspace(
    analytics_rls_env, monkeypatch
):
    import secrets
    from unittest.mock import AsyncMock
    from app.core.deps import _hash_api_key
    from app.core.token_encryption import encrypt_token
    from app.models import ApiKey
    from app.slices.analytics import overview_module

    client = analytics_rls_env["client"]
    alpha_headers = analytics_rls_env["alpha_headers"]
    beta_headers = analytics_rls_env["beta_headers"]
    default_headers = {"Authorization": alpha_headers["Authorization"]}
    ws_alpha = analytics_rls_env["ws_alpha"]
    user_id = analytics_rls_env["user_id"]
    suffix = analytics_rls_env["suffix"]
    session_factory = analytics_rls_env["session_factory"]
    engine = session_factory.kw["bind"]

    raw_bot_key = f"test-bot-ov-{secrets.token_hex(10)}"

    # Insert default workspace connection FIRST so unscoped .first() picks customer 111
    with session_factory() as db:
        db.add(
            ApiKey(
                id=f"test-key-ov-{suffix}",
                name="test-ov-bot",
                key_hash=_hash_api_key(raw_bot_key),
                scopes=["ads:read"],
                created_by_user_id=user_id,
            )
        )
        activate_workspace_rls(db, "default")
        db.add(
            GoogleAdsConnection(
                id=f"test-ov-def-{suffix}",
                workspace_id="default",
                user_id=user_id,
                customer_id="111000111",
                account_name="test-default-ga",
                encrypted_refresh_token=encrypt_token("test-def-refresh"),
                is_active=True,
            )
        )
        db.commit()

    with session_factory() as db:
        activate_workspace_rls(db, ws_alpha)
        db.add(
            GoogleAdsConnection(
                id=f"test-ov-alpha-{suffix}",
                workspace_id=ws_alpha,
                user_id=user_id,
                customer_id="222000222",
                account_name="test-alpha-ga",
                encrypted_refresh_token=encrypt_token("test-alpha-refresh"),
                is_active=True,
            )
        )
        db.commit()

    async def fake_google_perf(_refresh, customer_id, date_preset="last_30d"):
        return [
            {
                "name": f"camp-{customer_id}",
                "cost": 15.0,
                "impressions": 200,
                "clicks": 10,
                "conversions": 2.0,
            }
        ]

    monkeypatch.setattr(overview_module, "get_valid_access_token", AsyncMock(return_value="tok"))
    monkeypatch.setattr(overview_module, "get_campaign_performance", fake_google_perf)

    try:
        alpha_ov = client.get("/api/v1/overview", headers=alpha_headers).json()
        assert [c["campaign_name"] for c in alpha_ov["campaigns"]] == ["camp-222000222"]

        beta_ov = client.get("/api/v1/overview", headers=beta_headers).json()
        assert beta_ov["campaigns"] == []

        def_ov = client.get("/api/v1/overview", headers=default_headers).json()
        assert [c["campaign_name"] for c in def_ov["campaigns"]] == ["camp-111000111"]

        bot_alpha = client.get(
            "/api/v1/bot/overview",
            headers={"Authorization": f"Bearer {raw_bot_key}", "X-Workspace-ID": ws_alpha},
        ).json()
        assert [c["campaign_name"] for c in bot_alpha["campaigns"]] == ["camp-222000222"]

        bot_def = client.get(
            "/api/v1/bot/overview",
            headers={"Authorization": f"Bearer {raw_bot_key}"},
        ).json()
        assert [c["campaign_name"] for c in bot_def["campaigns"]] == ["camp-111000111"]
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM google_ads_connections WHERE id IN (:d, :a)"),
                {"d": f"test-ov-def-{suffix}", "a": f"test-ov-alpha-{suffix}"},
            )
            conn.execute(
                text("DELETE FROM api_keys WHERE id = :kid"),
                {"kid": f"test-key-ov-{suffix}"},
            )
