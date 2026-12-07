"""Real PostgreSQL 15 Row-Level Security and workspace isolation tests for connections."""

from __future__ import annotations

import os
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

from app.core.rate_limit import limiter
from app.core.security import create_access_token, get_password_hash
from app.core.token_encryption import encrypt_token
from app.database import Base, get_db
from app.main import app
from app.services import leadrouter_service as lr_provider
from app.slices.catalog import Brand
from app.slices.connections import (
    GoogleAdsConnection,
    LeadRouterConnection,
    LeadRouterDefault,
    MetaAdsConnection,
    ProviderConnection,
    TikTokAdsConnection,
    verify_connection_exists,
)
from app.slices.platform import User, Workspace, WorkspaceMembership
from app.slices.rls import activate_workspace_rls, audit_database_rls, ensure_rls_foundation

limiter.enabled = False

CAMPAIGN_ALPHA_ID = "11111111-1111-4111-8111-111111111111"
PARTNER_ALPHA_ID = "33333333-3333-4333-8333-333333333333"
TEST_LR_KEY_ALPHA = "lr_test_workspace_alpha_portal_key"
CONNECTIONS_RLS_TABLES = (
    "account_snapshots",
    "account_sync_jobs",
    "google_ads_connections",
    "leadrouter_connections",
    "leadrouter_defaults",
    "meta_ads_connections",
    "tiktok_ads_connections",
)


def _require_isolated_postgres_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        raise RuntimeError("Connections RLS tests require an isolated localhost test_* PostgreSQL database")
    return url


@pytest.fixture
def rls_env(monkeypatch):
    url = _require_isolated_postgres_url()
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)
        assert audit_database_rls(conn, CONNECTIONS_RLS_TABLES) == []

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    suffix = uuid4().hex[:8]
    ws_alpha_id = f"test-ws-alpha-{suffix}"
    ws_beta_id = f"test-ws-beta-{suffix}"

    with session_factory() as db:
        ws_alpha = Workspace(id=ws_alpha_id, name="test-Workspace Alpha", is_active=True)
        ws_beta = Workspace(id=ws_beta_id, name="test-Workspace Beta", is_active=True)
        user_alpha = User(
            email=f"test-conn-alpha-{suffix}@example.com",
            hashed_password=get_password_hash("test-pass"),
            name="test-Alpha User",
            is_active=True,
        )
        user_beta = User(
            email=f"test-conn-beta-{suffix}@example.com",
            hashed_password=get_password_hash("test-pass"),
            name="test-Beta User",
            is_active=True,
        )
        db.add_all([ws_alpha, ws_beta, user_alpha, user_beta])
        db.flush()
        db.add_all(
            [
                WorkspaceMembership(
                    workspace_id=ws_alpha_id,
                    user_id=user_alpha.id,
                    role="admin",
                    is_active=True,
                ),
                WorkspaceMembership(
                    workspace_id=ws_beta_id,
                    user_id=user_alpha.id,
                    role="admin",
                    is_active=True,
                ),
                WorkspaceMembership(
                    workspace_id=ws_beta_id,
                    user_id=user_beta.id,
                    role="admin",
                    is_active=True,
                ),
            ]
        )
        alpha_brand = Brand(workspace_id=ws_alpha_id, name=f"test-alpha-brand-{suffix}")
        db.add(alpha_brand)
        db.commit()
        user_alpha_id = user_alpha.id
        user_beta_id = user_beta.id
        alpha_brand_id = alpha_brand.id

    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/partner/me":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "partnerId": PARTNER_ALPHA_ID,
                        "partnerName": "test-Alpha Partner",
                        "role": "partner",
                    }
                },
            )
        limit = int(request.url.params.get("limit", 100))
        offset = int(request.url.params.get("offset", 0))
        rows = [
            {
                "id": CAMPAIGN_ALPHA_ID,
                "name": "test-Alpha Solar",
                "offerName": "test-Alpha Offer",
                "status": "active",
                "leadCount": 5,
            }
        ]
        page_rows = rows[offset : offset + limit]
        return httpx.Response(
            200,
            json={
                "data": page_rows,
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "total": len(rows),
                    "hasMore": offset + len(page_rows) < len(rows),
                },
            },
        )

    monkeypatch.setattr(
        lr_provider,
        "make_client",
        lambda: httpx.Client(transport=httpx.MockTransport(transport), follow_redirects=False),
    )

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    alpha_token = create_access_token({"sub": user_alpha_id})
    beta_token = create_access_token({"sub": user_beta_id})

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "session_factory": session_factory,
                "ws_alpha": ws_alpha_id,
                "ws_beta": ws_beta_id,
                "user_alpha_id": user_alpha_id,
                "user_beta_id": user_beta_id,
                "alpha_brand_id": alpha_brand_id,
                "alpha_headers_ws_alpha": {
                    "Authorization": f"Bearer {alpha_token}",
                    "X-Workspace-ID": ws_alpha_id,
                },
                "alpha_headers_ws_beta": {
                    "Authorization": f"Bearer {alpha_token}",
                    "X-Workspace-ID": ws_beta_id,
                },
                "beta_headers_ws_beta": {
                    "Authorization": f"Bearer {beta_token}",
                    "X-Workspace-ID": ws_beta_id,
                },
                "beta_headers_ws_alpha": {
                    "Authorization": f"Bearer {beta_token}",
                    "X-Workspace-ID": ws_alpha_id,
                },
            }
    finally:
        app.dependency_overrides.clear()
        with session_factory() as cleanup_db:
            cleanup_db.execute(
                text("DELETE FROM brands WHERE id = :brand_id"),
                {"brand_id": alpha_brand_id},
            )
            cleanup_db.execute(
                text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                {"ua": user_alpha_id, "ub": user_beta_id},
            )
            cleanup_db.execute(
                text("DELETE FROM workspaces WHERE id IN (:wa, :wb)"),
                {"wa": ws_alpha_id, "wb": ws_beta_id},
            )
            cleanup_db.commit()
        engine.dispose()


def test_leadrouter_connections_and_defaults_enforce_workspace_rls(rls_env):
    client = rls_env["client"]
    ws_alpha = rls_env["ws_alpha"]
    ws_beta = rls_env["ws_beta"]
    brand_id = rls_env["alpha_brand_id"]

    # Non-member request targeting Workspace Alpha fails closed with 404
    denied = client.get(
        "/api/v1/leadrouter/connection",
        headers=rls_env["beta_headers_ws_alpha"],
    )
    assert denied.status_code == 404

    # Connect LeadRouter and save a default inside Workspace Alpha
    put_conn = client.put(
        "/api/v1/leadrouter/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
        json={"apiKey": TEST_LR_KEY_ALPHA, "accountType": "partner"},
    )
    assert put_conn.status_code == 200, put_conn.text
    conn_id = put_conn.json()["data"]["id"]

    put_def = client.put(
        f"/api/v1/leadrouter/defaults/brand/{brand_id}",
        headers=rls_env["alpha_headers_ws_alpha"],
        json={"campaignId": CAMPAIGN_ALPHA_ID, "connectionId": conn_id},
    )
    assert put_def.status_code == 200, put_def.text

    # Workspace Beta user cannot list, read, use, or delete Workspace Alpha's connection or defaults
    assert client.get(
        "/api/v1/leadrouter/connection",
        headers=rls_env["beta_headers_ws_beta"],
    ).json() == {"data": None}
    assert (
        client.get(
            "/api/v1/leadrouter/defaults",
            headers=rls_env["beta_headers_ws_beta"],
        ).json()["data"]
        == []
    )
    assert (
        client.get(
            f"/api/v1/leadrouter/defaults/brand/{brand_id}",
            headers=rls_env["beta_headers_ws_beta"],
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/api/v1/leadrouter/campaigns",
            headers=rls_env["beta_headers_ws_beta"],
        ).status_code
        == 409
    )
    assert (
        client.delete(
            "/api/v1/leadrouter/connection",
            headers=rls_env["beta_headers_ws_beta"],
        ).status_code
        == 200
    )

    # Even User Alpha when operating in Workspace Beta cannot see or delete Workspace Alpha's rows
    assert client.get(
        "/api/v1/leadrouter/connection",
        headers=rls_env["alpha_headers_ws_beta"],
    ).json() == {"data": None}
    assert (
        client.get(
            "/api/v1/leadrouter/defaults",
            headers=rls_env["alpha_headers_ws_beta"],
        ).json()["data"]
        == []
    )
    client.delete(
        "/api/v1/leadrouter/connection",
        headers=rls_env["alpha_headers_ws_beta"],
    )

    # Workspace Alpha connection and default remain intact
    alpha_conn = client.get(
        "/api/v1/leadrouter/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["data"]
    assert alpha_conn is not None and alpha_conn["id"] == conn_id
    alpha_defaults = client.get(
        "/api/v1/leadrouter/defaults",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["data"]
    assert len(alpha_defaults) == 1
    assert alpha_defaults[0]["resourceId"] == brand_id

    # Verify PostgreSQL kernel RLS directly on a database session in Workspace Beta
    with rls_env["session_factory"]() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        assert db_beta.query(LeadRouterConnection).all() == []
        assert db_beta.query(LeadRouterDefault).all() == []
        assert verify_connection_exists(db_beta, ws_beta, "leadrouter", conn_id) is False
        upd = db_beta.execute(
            text("UPDATE leadrouter_connections SET account_name = 'hijacked' WHERE id = :cid"),
            {"cid": conn_id},
        )
        assert upd.rowcount == 0
        with pytest.raises(DBAPIError):
            db_beta.execute(
                text(
                    "INSERT INTO leadrouter_connections "
                    "(id, workspace_id, user_id, account_type, account_name, encrypted_api_key) "
                    "VALUES (:id, :ws, :uid, 'partner', 'test-spoof', 'cipher')"
                ),
                {"id": f"test-spoof-{uuid4().hex[:8]}", "ws": ws_alpha, "uid": rls_env["user_beta_id"]},
            )
        db_beta.rollback()

    with rls_env["session_factory"]() as db_alpha:
        activate_workspace_rls(db_alpha, ws_alpha)
        assert verify_connection_exists(db_alpha, ws_alpha, "leadrouter", conn_id) is True


def test_google_and_tiktok_connections_enforce_workspace_rls_and_service_contract(rls_env):
    client = rls_env["client"]
    ws_alpha = rls_env["ws_alpha"]
    ws_beta = rls_env["ws_beta"]

    with rls_env["session_factory"]() as db:
        activate_workspace_rls(db, ws_alpha)
        google_conn = GoogleAdsConnection(
            workspace_id=ws_alpha,
            user_id=rls_env["user_alpha_id"],
            customer_id="1234567890",
            account_name="test-Alpha Google Ads",
            encrypted_refresh_token=encrypt_token("test-google-refresh"),
            is_active=True,
        )
        tiktok_conn = TikTokAdsConnection(
            workspace_id=ws_alpha,
            user_id=rls_env["user_alpha_id"],
            advertiser_id="9876543210",
            account_name="test-Alpha TikTok Ads",
            encrypted_refresh_token=encrypt_token("test-tiktok-refresh"),
            is_active=True,
        )
        meta_conn = MetaAdsConnection(
            workspace_id=ws_alpha,
            user_id=rls_env["user_alpha_id"],
            ad_account_id="act_555555",
            account_name="test-Alpha Meta Ads",
            encrypted_access_token=encrypt_token("test-meta-access"),
            is_active=True,
        )
        db.add_all([google_conn, tiktok_conn, meta_conn])
        db.flush()
        google_id = google_conn.id
        tiktok_id = tiktok_conn.id
        meta_id = meta_conn.id
        db.commit()

    # Workspace Alpha sees active Google and TikTok connections
    assert client.get(
        "/api/v1/google-ads/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["connected"] is True
    assert len(
        client.get(
            "/api/v1/google-ads/connections",
            headers=rls_env["alpha_headers_ws_alpha"],
        ).json()["connections"]
    ) == 1
    assert client.get(
        "/api/v1/tiktok-ads/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["connected"] is True

    # Workspace Beta (both User Beta and User Alpha under X-Workspace-ID: test-ws-beta) cannot see or mutate them
    for headers in (rls_env["beta_headers_ws_beta"], rls_env["alpha_headers_ws_beta"]):
        assert client.get("/api/v1/google-ads/connection", headers=headers).json() == {
            "connected": False
        }
        assert client.get("/api/v1/google-ads/connections", headers=headers).json() == {
            "connections": []
        }
        assert (
            client.post(
                "/api/v1/google-ads/connection/select",
                headers=headers,
                json={"customer_id": "123-456-7890"},
            ).status_code
            == 404
        )
        client.delete("/api/v1/google-ads/connection", headers=headers)

        assert client.get("/api/v1/tiktok-ads/connection", headers=headers).json() == {
            "connected": False
        }
        assert client.get("/api/v1/tiktok-ads/connections", headers=headers).json() == {
            "connections": []
        }
        assert (
            client.post(
                "/api/v1/tiktok-ads/connection/select",
                headers=headers,
                json={"advertiser_id": "9876543210"},
            ).status_code
            == 404
        )
        client.delete("/api/v1/tiktok-ads/connection", headers=headers)

    # Confirm Workspace Alpha connections stayed active after Beta disconnect attempts
    assert client.get(
        "/api/v1/google-ads/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["connected"] is True
    assert client.get(
        "/api/v1/tiktok-ads/connection",
        headers=rls_env["alpha_headers_ws_alpha"],
    ).json()["connected"] is True

    # Verify cross-slice service contract verify_connection_exists across workspaces and platforms
    with rls_env["session_factory"]() as db_alpha:
        activate_workspace_rls(db_alpha, ws_alpha)
        assert verify_connection_exists(db_alpha, ws_alpha, "google-ads", google_id) is True
        assert verify_connection_exists(db_alpha, ws_alpha, "tiktok-ads", tiktok_id) is True
        assert verify_connection_exists(db_alpha, ws_alpha, "meta", meta_id) is True
        assert verify_connection_exists(db_alpha, ws_alpha, "google-ads", "missing-id") is False

    with rls_env["session_factory"]() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        assert verify_connection_exists(db_beta, ws_beta, "google-ads", google_id) is False
        assert verify_connection_exists(db_beta, ws_beta, "tiktok-ads", tiktok_id) is False
        assert verify_connection_exists(db_beta, ws_beta, "meta", meta_id) is False
        with pytest.raises(ValueError):
            verify_connection_exists(db_beta, ws_beta, "unknown-platform", google_id)

    # Verify global ProviderConnection check works without workspace leakage
    with rls_env["session_factory"]() as db_global:
        existing_provider = db_global.get(ProviderConnection, "gemini")
        created_provider = False
        if existing_provider is None:
            db_global.add(ProviderConnection(provider="gemini", status="not_configured"))
            db_global.commit()
            created_provider = True
        try:
            assert verify_connection_exists(db_global, ws_alpha, "provider", "gemini") is True
            assert verify_connection_exists(db_global, ws_alpha, "provider", "nonexistent") is False
        finally:
            if created_provider:
                row = db_global.get(ProviderConnection, "gemini")
                if row is not None:
                    db_global.delete(row)
                    db_global.commit()


def test_oauth_callbacks_persist_to_initiating_workspace_without_redirect_headers(
    rls_env, monkeypatch
):
    from unittest.mock import AsyncMock
    from urllib.parse import parse_qs, urlsplit as split_url
    from app.core.config import settings
    from app.slices.connections import google_ads_router, tiktok_ads_router
    from app.slices.delivery import facebook_module as routes_facebook

    client = rls_env["client"]
    alpha_ws_headers = rls_env["alpha_headers_ws_alpha"]
    alpha_beta_headers = rls_env["alpha_headers_ws_beta"]
    alpha_default_headers = {"Authorization": alpha_ws_headers["Authorization"]}

    monkeypatch.setattr(settings, "GOOGLE_ADS_CLIENT_ID", "test-google-client")
    monkeypatch.setattr(settings, "GOOGLE_ADS_CLIENT_SECRET", "test-google-secret")
    monkeypatch.setattr(settings, "GOOGLE_ADS_DEVELOPER_TOKEN", "test-google-dev")
    monkeypatch.setattr(settings, "TIKTOK_ADS_APP_ID", "test-tiktok-app")
    monkeypatch.setattr(settings, "TIKTOK_ADS_APP_SECRET", "test-tiktok-secret")
    monkeypatch.setattr(settings, "FACEBOOK_APP_ID", "test-fb-app")
    monkeypatch.setattr(settings, "FACEBOOK_APP_SECRET", "test-fb-secret")
    monkeypatch.setattr(
        settings,
        "FACEBOOK_OAUTH_REDIRECT_URI",
        "http://localhost:8000/api/v1/facebook/oauth/callback",
    )

    monkeypatch.setattr(
        google_ads_router,
        "exchange_code_for_tokens",
        AsyncMock(return_value={"access_token": "test-ga-access", "refresh_token": "test-ga-refresh"}),
    )
    monkeypatch.setattr(
        google_ads_router,
        "list_accessible_customers",
        AsyncMock(return_value=["2223334444"]),
    )
    monkeypatch.setattr(
        tiktok_ads_router,
        "exchange_code_for_tokens",
        AsyncMock(
            return_value={
                "access_token": "test-tt-access",
                "refresh_token": "test-tt-refresh",
                "advertiser_ids": ["777888999"],
            }
        ),
    )
    monkeypatch.setattr(
        routes_facebook,
        "exchange_code",
        AsyncMock(return_value={"access_token": "test-fb-access", "expires_in": 3600}),
    )
    monkeypatch.setattr(
        routes_facebook,
        "list_ad_accounts",
        AsyncMock(return_value=[{"id": "act_555666", "name": "test-Alpha Meta"}]),
    )

    # 1. CORS preflight must permit X-Workspace-ID for cross-origin browser clients
    preflight = client.options(
        "/api/v1/brands/",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization, X-Workspace-ID",
        },
    )
    assert preflight.status_code == 200, preflight.text
    assert "x-workspace-id" in preflight.headers.get("access-control-allow-headers", "").lower()

    # 2. Start OAuth in ws_alpha, complete top-level browser redirect WITHOUT X-Workspace-ID
    for start_path, cb_path, code_param in (
        ("/api/v1/google-ads/oauth/start", "/api/v1/google-ads/oauth/callback", "code"),
        ("/api/v1/tiktok-ads/oauth/start", "/api/v1/tiktok-ads/oauth/callback", "auth_code"),
        ("/api/v1/facebook/oauth/start", "/api/v1/facebook/oauth/callback", "code"),
    ):
        start_res = client.get(start_path, headers=alpha_ws_headers)
        assert start_res.status_code == 200, (start_path, start_res.text)
        oauth_url = start_res.json()["oauth_url"]
        state = parse_qs(split_url(oauth_url).query)["state"][0]
        client.cookies.set("oauth_state", state)
        cb_res = client.get(
            cb_path,
            params={code_param: "test-oauth-code", "state": state},
            follow_redirects=False,
        )
        assert cb_res.status_code in (302, 307), (cb_path, cb_res.status_code, cb_res.text)

    # 3. Initiating workspace ws_alpha sees all 3 connections; ws_beta and default see none
    for status_path in (
        "/api/v1/google-ads/connection",
        "/api/v1/tiktok-ads/connection",
        "/api/v1/facebook/connection",
    ):
        assert client.get(status_path, headers=alpha_ws_headers).json()["connected"] is True, status_path
        assert client.get(status_path, headers=alpha_beta_headers).json()["connected"] is False, status_path
        assert client.get(status_path, headers=alpha_default_headers).json()["connected"] is False, status_path
