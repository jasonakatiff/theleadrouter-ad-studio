"""Regression tests for Claude Opus 5.6 deep security review findings (H1-H4, M1, M4, M7)."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import secrets
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi import status

from app.core.deps import _hash_api_key
from app.core.security import create_access_token, get_password_hash
from app.models import ApiKey, RefreshToken, User
from app.services.facebook_service import (
    FacebookService,
    sanitize_meta_error,
    validate_meta_account_id,
    validate_meta_object_id,
)


# ---------------------------------------------------------------------------
# H1: Pre-auth request body limit & unauthenticated upload rejection
# ---------------------------------------------------------------------------

def test_h1_rejects_oversized_unauthenticated_login_body(client):
    oversized = b'{"email":"a@example.com","password":"' + (b"x" * (3 * 1024 * 1024)) + b'"}'
    response = client.post(
        "/api/v1/auth/login/json",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_h1_rejects_unauthenticated_upload_before_body_spooling(client):
    response = client.post(
        "/api/v1/uploads/",
        content=b"0" * 1024,
        headers={"Content-Type": "multipart/form-data; boundary=test", "Content-Length": str(600 * 1024 * 1024)},
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# H2: Meta access token never leaks in error responses
# ---------------------------------------------------------------------------

def test_h2_meta_connection_error_never_leaks_access_token(client, auth_headers):
    secret_token = "EAAB_SECRET_LEAK_TEST_TOKEN_999"
    leaking_error = RuntimeError(
        f"HTTPConnectionPool(host='graph.facebook.com', port=443): Max retries exceeded with url: "
        f"/v24.0/act_111/campaigns?access_token={secret_token}&appsecret_proof=deadbeef&fields=id,name"
    )
    mock_service = MagicMock()
    mock_service.get_campaigns.side_effect = leaking_error
    mock_service.get_adsets.side_effect = leaking_error
    mock_service.get_insights.side_effect = leaking_error
    mock_service.get_ad_accounts.side_effect = leaking_error
    mock_service.ad_account_id = "act_111"

    from app.main import app
    from app.api.v1.facebook import get_facebook_service

    app.dependency_overrides[get_facebook_service] = lambda: mock_service
    try:
        for path in (
            "/api/v1/facebook/campaigns",
            "/api/v1/facebook/adsets",
            "/api/v1/facebook/insights",
            "/api/v1/facebook/accounts",
        ):
            res = client.get(path, headers=auth_headers)
            assert res.status_code == 500
            assert secret_token not in res.text
            assert "access_token=" not in res.text
            assert "appsecret_proof=" not in res.text
    finally:
        app.dependency_overrides.pop(get_facebook_service, None)

    with patch("app.api.v1.overview.resolve_facebook_service", return_value=mock_service):
        res_overview = client.get("/api/v1/overview", headers=auth_headers)
        assert res_overview.status_code == 200
        assert secret_token not in res_overview.text
        assert "access_token=" not in res_overview.text


def test_h2_sanitize_meta_error_redacts_query_secrets():
    msg = sanitize_meta_error(ValueError("bad url ?access_token=EAAB12345&appsecret_proof=abcde"))
    assert "EAAB12345" not in msg
    assert "abcde" not in msg
    assert "access_token=[REDACTED]" in msg


# ---------------------------------------------------------------------------
# H3: Strict Meta ID validation blocks Graph API path/query injection
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_id",
    [
        "me/businesses#",
        "999?method=delete#",
        "999?method=post&status=ACTIVE#",
        "../999",
        "123%2F456",
        "",
        "abc",
    ],
)
def test_h3_validate_meta_object_id_rejects_injection(bad_id):
    with pytest.raises(ValueError):
        validate_meta_object_id(bad_id, "campaign_id")


@pytest.mark.parametrize(
    "bad_account",
    [
        "act_1/../999?method=delete#",
        "act_123/campaigns",
        "me",
        "act_",
        "123?method=delete",
    ],
)
def test_h3_validate_meta_account_id_rejects_injection(bad_account):
    with pytest.raises(ValueError):
        validate_meta_account_id(bad_account)


def test_h3_facebook_routes_reject_forged_graph_ids(client, auth_headers):
    service = FacebookService.__new__(FacebookService)
    service.access_token = "EAAB_DUMMY"
    service.ad_account_id = "act_111"
    service.app_id = None
    service.app_secret = None
    service.api = MagicMock()
    service.account = MagicMock()

    from app.main import app
    from app.api.v1.facebook import get_facebook_service

    app.dependency_overrides[get_facebook_service] = lambda: service
    try:
        r1 = client.get("/api/v1/facebook/adsets?campaign_id=999%3Fmethod%3Ddelete%23", headers=auth_headers)
        assert r1.status_code == 422
        r2 = client.get("/api/v1/facebook/ads?adset_id=me/businesses", headers=auth_headers)
        assert r2.status_code == 422
        r3 = client.get("/api/v1/facebook/campaigns?ad_account_id=act_1/../999%3Fmethod%3Ddelete", headers=auth_headers)
        assert r3.status_code == 422
    finally:
        app.dependency_overrides.pop(get_facebook_service, None)


# ---------------------------------------------------------------------------
# H4: Write-scope API keys cannot mutate /auth/me or call superuser routes
# ---------------------------------------------------------------------------

def test_h4_write_api_key_blocked_from_put_auth_me_and_superuser_routes(
    client, db_session, test_user
):
    test_user.is_superuser = True
    db_session.commit()

    raw_key = f"bw_live_{secrets.token_urlsafe(24)}"
    db_session.add(
        ApiKey(
            name="write-key",
            key_hash=_hash_api_key(raw_key),
            scopes=["platform:read", "platform:write"],
            created_by_user_id=test_user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
    )
    db_session.commit()
    key_headers = {"Authorization": f"Bearer {raw_key}"}

    assert client.get("/api/v1/auth/me", headers=key_headers).status_code == 200
    assert (
        client.put(
            "/api/v1/auth/me",
            headers=key_headers,
            json={"email": test_user.email, "name": "Hijacked", "password": "NewPassword1234!"},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/users/", headers=key_headers).status_code == 403
    assert (
        client.put(
            f"/api/v1/users/{test_user.id}",
            headers=key_headers,
            json={"password": "NewPassword1234!"},
        ).status_code
        == 403
    )


# ---------------------------------------------------------------------------
# M1: Password changes and admin resets revoke refresh tokens & API keys
# ---------------------------------------------------------------------------

def test_m1_password_change_and_admin_reset_revoke_sessions(client, db_session, test_user):
    # Login via browser to obtain a real refresh token
    test_user.hashed_password = get_password_hash("InitialPass1234!")
    test_user.is_superuser = True
    db_session.commit()

    login_res = client.post(
        "/api/v1/auth/login/json",
        json={"email": test_user.email, "password": "InitialPass1234!"},
    )
    assert login_res.status_code == 200
    tokens = login_res.json()
    browser_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # Change own password via browser session -> old refresh token must fail
    put_res = client.put(
        "/api/v1/auth/me",
        headers=browser_headers,
        json={"email": test_user.email, "name": test_user.name, "password": "RotatedPass1234!"},
    )
    assert put_res.status_code == 200
    refresh_res = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh_res.status_code == 401

    # Admin reset on another user -> revokes both refresh tokens and active API keys
    victim = User(
        id=str(uuid4()),
        email=f"victim-{uuid4()}@example.com",
        name="Victim",
        hashed_password=get_password_hash("VictimPass1234!"),
        is_active=True,
    )
    db_session.add(victim)
    db_session.commit()

    victim_login = client.post(
        "/api/v1/auth/login/json",
        json={"email": victim.email, "password": "VictimPass1234!"},
    ).json()
    raw_victim_key = f"bw_live_{secrets.token_urlsafe(24)}"
    db_session.add(
        ApiKey(
            name="victim-key",
            key_hash=_hash_api_key(raw_victim_key),
            scopes=["platform:read"],
            created_by_user_id=victim.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
    )
    db_session.commit()

    reset_res = client.put(
        f"/api/v1/users/{victim.id}",
        headers=browser_headers,
        json={"password": "AdminResetPass1234!"},
    )
    assert reset_res.status_code == 200
    assert (
        client.post("/api/v1/auth/refresh", json={"refresh_token": victim_login["refresh_token"]}).status_code
        == 401
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {raw_victim_key}"}).status_code
        == 401
    )


# ---------------------------------------------------------------------------
# M4: Ads Library token is not printed when httpx raises an HTTP error
# ---------------------------------------------------------------------------

def test_m4_brand_scraper_does_not_print_ads_library_token(capsys):
    import asyncio
    from app.services.brand_scraper import BrandScraperService

    secret_token = "EAAB_ADS_LIBRARY_SECRET_777"
    svc = BrandScraperService(db=MagicMock())
    svc.access_token = secret_token

    req = httpx.Request("GET", f"https://graph.facebook.com/v24.0/ads_archive?access_token={secret_token}")
    resp = httpx.Response(400, request=req)
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = resp

    with (
        patch("app.services.brand_scraper.httpx.AsyncClient", return_value=mock_client),
        patch.object(svc, "_playwright_scrape_ads", new=AsyncMock(return_value=[])),
    ):
        asyncio.run(svc._fetch_page_ads("123456", limit=5))

    captured = capsys.readouterr()
    assert secret_token not in captured.out
    assert secret_token not in captured.err
    assert "access_token=" not in captured.out


# ---------------------------------------------------------------------------
# M7: Legacy bot keys honor expiry and disabled owners
# ---------------------------------------------------------------------------

def test_m7_legacy_bot_key_rejects_expired_and_disabled_owner(client, db_session):
    active_owner = User(
        id=str(uuid4()),
        email=f"bot-active-{uuid4()}@example.com",
        hashed_password="unused",
        is_active=True,
    )
    disabled_owner = User(
        id=str(uuid4()),
        email=f"bot-disabled-{uuid4()}@example.com",
        hashed_password="unused",
        is_active=False,
    )
    db_session.add_all([active_owner, disabled_owner])
    db_session.commit()

    expired_raw = f"ads_studio_{secrets.token_urlsafe(16)}"
    disabled_raw = f"ads_studio_{secrets.token_urlsafe(16)}"
    valid_raw = f"ads_studio_{secrets.token_urlsafe(16)}"
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            ApiKey(
                name="expired-bot",
                key_hash=_hash_api_key(expired_raw),
                scopes=["ads:read"],
                created_by_user_id=active_owner.id,
                expires_at=now - timedelta(days=1),
            ),
            ApiKey(
                name="disabled-owner-bot",
                key_hash=_hash_api_key(disabled_raw),
                scopes=["ads:read"],
                created_by_user_id=disabled_owner.id,
                expires_at=now + timedelta(days=30),
            ),
            ApiKey(
                name="valid-bot",
                key_hash=_hash_api_key(valid_raw),
                scopes=["ads:read"],
                created_by_user_id=active_owner.id,
                expires_at=now + timedelta(days=30),
            ),
        ]
    )
    db_session.commit()

    assert client.get("/api/v1/bot/connections", headers={"Authorization": f"Bearer {expired_raw}"}).status_code == 401
    assert client.get("/api/v1/bot/connections", headers={"Authorization": f"Bearer {disabled_raw}"}).status_code == 401
    assert client.get("/api/v1/bot/connections", headers={"Authorization": f"Bearer {valid_raw}"}).status_code == 200
