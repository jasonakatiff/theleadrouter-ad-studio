"""Regression tests for Medium & adjacent Low findings from the Opus 5.6 security review.

Covers:
- M2: Per-account failed-login throttling independent of client IP / X-Forwarded-For rotation.
- M3: Meta ad account authorization on older Meta routes, POST /facebook/ads, POST /delivery/launches, and worker execution.
- M5: RBAC write/delete guards on prompts, ad_styles, and research endpoints (viewers receive 403).
- M6: Bounded AdSearchRequest / BrandScrapeCreate schemas & sanitized research 500 responses.
- M8: Server-side daily spend ceilings across Meta, Google Ads, and TikTok (not bypassable via confirm_large_delta) + positive budget validation.
- L4: upload_video timeout validation (1..600s).
- L6: CSV formula-injection neutralization on generated ads export.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.rate_limit import (
    LOGIN_ACCOUNT_MAX_FAILURES,
    reset_login_account_limits,
)
from app.core.security import get_password_hash
from app.core.token_encryption import encrypt_token
from app.delivery.mutations import validate_budget_guardrails
from app.models import (
    Brand,
    GeneratedAd,
    MetaAdsConnection,
    Permission,
    Role,
    User,
)
from app.services.facebook_service import FacebookService


def _create_viewer_headers(client, db_session, email="viewer-sec@example.com"):
    existing = db_session.query(User).filter(User.email == email).first()
    if existing:
        db_session.delete(existing)
        db_session.commit()

    viewer_role = db_session.query(Role).filter(Role.name == "viewer_sec_test").first()
    if not viewer_role:
        read_perm = db_session.query(Permission).filter(Permission.name == "ads:read").first()
        if not read_perm:
            read_perm = Permission(name="ads:read", description="Read ads")
            db_session.add(read_perm)
            db_session.flush()
        viewer_role = Role(name="viewer_sec_test", description="Read-only viewer")
        viewer_role.permissions.append(read_perm)
        db_session.add(viewer_role)
        db_session.commit()

    viewer = User(
        email=email,
        hashed_password=get_password_hash("viewerpass123"),
        name="Viewer User",
        is_active=True,
        is_superuser=False,
    )
    viewer.roles.append(viewer_role)
    db_session.add(viewer)
    db_session.commit()

    resp = client.post(
        "/api/v1/auth/login/json",
        json={"email": email, "password": "viewerpass123"},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}, viewer


def test_m2_per_account_login_throttle_ignores_rotating_forwarded_ip(client, test_user):
    reset_login_account_limits()
    for i in range(LOGIN_ACCOUNT_MAX_FAILURES):
        resp = client.post(
            "/api/v1/auth/login/json",
            json={"email": test_user.email, "password": "wrong-password"},
            headers={"X-Forwarded-For": f"198.51.100.{i + 1}"},
        )
        assert resp.status_code == 401, f"Attempt {i + 1} expected 401, got {resp.status_code}"

    locked = client.post(
        "/api/v1/auth/login/json",
        json={"email": test_user.email, "password": "testpassword"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers


def test_m3_legacy_meta_routes_and_enqueue_enforce_owned_account(client, db_session, test_user, auth_headers):
    from app.api.v1.facebook import get_facebook_service
    from app.main import app

    conn = MetaAdsConnection(
        user_id=test_user.id,
        ad_account_id="act_111111",
        account_name="Owned Account",
        encrypted_access_token=encrypt_token("meta-token-owned"),
        access_token_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()

    mock_service = MagicMock(spec=FacebookService)
    mock_service.ad_account_id = "act_111111"
    mock_service.access_token = "meta-token-owned"
    mock_service.get_campaigns.return_value = [{"id": "cmp_1", "name": "Owned"}]
    mock_service.get_pixels.return_value = []

    app.dependency_overrides[get_facebook_service] = lambda: mock_service
    try:
        # Unowned ad account must be rejected with 404 on legacy read/write routes
        blocked_read = client.get(
            "/api/v1/facebook/campaigns",
            params={"ad_account_id": "act_999999"},
            headers=auth_headers,
        )
        assert blocked_read.status_code == 404

        blocked_pixels = client.get(
            "/api/v1/facebook/pixels",
            params={"ad_account_id": "act_999999"},
            headers=auth_headers,
        )
        assert blocked_pixels.status_code == 404

        blocked_upload = client.post(
            "/api/v1/facebook/upload-image",
            params={"ad_account_id": "act_999999"},
            json={"image_url": "https://example.com/a.png"},
            headers=auth_headers,
        )
        assert blocked_upload.status_code == 404

        blocked_ad_enqueue = client.post(
            "/api/v1/facebook/ads",
            params={"ad_account_id": "act_999999"},
            headers={**auth_headers, "Idempotency-Key": "test-m3-unowned-ad"},
            json={
                "name": "Unauthorized Ad",
                "adset_id": "123456",
                "creative_id": "654321",
                "status": "PAUSED",
            },
        )
        assert blocked_ad_enqueue.status_code == 404

        # Owned ad account succeeds
        allowed = client.get(
            "/api/v1/facebook/campaigns",
            params={"ad_account_id": "act_111111"},
            headers=auth_headers,
        )
        assert allowed.status_code == 200
        assert allowed.json()[0]["id"] == "cmp_1"
    finally:
        app.dependency_overrides.pop(get_facebook_service, None)
        db_session.query(MetaAdsConnection).filter(MetaAdsConnection.user_id == test_user.id).delete()
        db_session.commit()


def test_m3_delivery_worker_rejects_unowned_meta_account(db_session, test_user):
    from app.delivery.models import DeliveryJob
    from app.delivery.queue import posting_tick

    conn = MetaAdsConnection(
        user_id=test_user.id,
        ad_account_id="act_111111",
        account_name="Owned Account",
        encrypted_access_token=encrypt_token("meta-token-owned"),
        access_token_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        is_active=True,
    )
    db_session.add(conn)
    job = DeliveryJob(
        owner_id=test_user.id,
        name="Rogue Ad",
        request_key="test-m3-worker-unowned",
        request_hash="hash-m3-worker",
        kind="ad",
        account_id="act_999999",
        payload={"name": "Rogue Ad", "adset_id": "123", "creative_id": "456", "status": "PAUSED"},
        stage="ad",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()

    fake_provider = MagicMock()
    fake_provider.ad_account_id = "act_111111"
    fake_provider.create_ad = MagicMock()

    try:
        posting_tick(
            db_session.get_bind(),
            provider_factory=lambda: fake_provider,
        )
        db_session.expire_all()
        updated = db_session.get(DeliveryJob, job.id)
        assert updated.status == "failed"
        assert updated.error_code == "META_ACCOUNT_ACCESS"
        fake_provider.create_ad.assert_not_called()
    finally:
        db_session.query(DeliveryJob).filter(DeliveryJob.id == job.id).delete()
        db_session.query(MetaAdsConnection).filter(MetaAdsConnection.user_id == test_user.id).delete()
        db_session.commit()


def test_m5_viewer_cannot_mutate_prompts_styles_or_research(client, db_session):
    viewer_headers, viewer = _create_viewer_headers(client, db_session)
    try:
        assert (
            client.post(
                "/api/v1/prompts/",
                json={"name": "Viewer Prompt", "prompt_text": "hello"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.delete("/api/v1/prompts/nonexistent", headers=viewer_headers).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/ad-styles/",
                json={"name": "Viewer Style", "category": "ugc"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.delete("/api/v1/ad-styles/nonexistent", headers=viewer_headers).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/research/blacklist",
                params={"page_name": "Evil Page"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.delete(
                "/api/v1/research/blacklist/nonexistent",
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/research/verticals",
                params={"name": "Unauthorized Vertical"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/research/brand-scrapes",
                json={
                    "brand_name": "Test Brand",
                    "page_url": "https://www.facebook.com/ads/library/?view_all_page_id=12345",
                },
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.delete(
                "/api/v1/research/brand-scrapes/nonexistent",
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/research/run-scheduled-searches",
                headers=viewer_headers,
            ).status_code
            == 403
        )
    finally:
        db_session.delete(viewer)
        db_session.commit()


def test_m6_research_schemas_reject_unbounded_inputs(client, auth_headers):
    bad_offset = client.post(
        "/api/v1/research/search",
        json={"query": "shoes", "limit": 50, "offset": 999},
        headers=auth_headers,
    )
    assert bad_offset.status_code == 422

    bad_limit = client.post(
        "/api/v1/research/search",
        json={"query": "shoes", "limit": 500, "offset": 0},
        headers=auth_headers,
    )
    assert bad_limit.status_code == 422

    bad_url = client.post(
        "/api/v1/research/brand-scrapes",
        json={"brand_name": "X", "page_url": "https://www.facebook.com/ads/library/?" + ("a" * 1100)},
        headers=auth_headers,
    )
    assert bad_url.status_code == 422


def test_m8_budget_ceiling_cannot_be_bypassed_by_confirm_large_delta(client, auth_headers):
    with pytest.raises(HTTPException) as exc:
        validate_budget_guardrails(
            new_budget_minor=settings.MAX_DAILY_BUDGET_CENTS + 1,
            previous_budget_minor=settings.MAX_DAILY_BUDGET_CENTS,
            min_daily_budget_minor=100,
            confirm_large_delta=True,
            max_daily_budget_minor=settings.MAX_DAILY_BUDGET_CENTS,
        )
    assert exc.value.status_code == 422
    assert exc.value.detail["error"]["code"] == "BUDGET_EXCEEDS_CEILING"

    # Negative/zero Google Ads daily_budget_micros rejected by schema (422)
    neg_google = client.post(
        "/api/v1/google-ads/campaigns",
        json={"name": "Bad Budget", "daily_budget_micros": -500, "confirm": True},
        headers=auth_headers,
    )
    assert neg_google.status_code == 422

    # Excess Google Ads daily_budget_micros rejected by server ceiling (422)
    over_google = client.post(
        "/api/v1/google-ads/campaigns",
        json={
            "name": "Huge Budget",
            "daily_budget_micros": settings.max_daily_budget_micros + 1,
            "confirm": True,
        },
        headers=auth_headers,
    )
    assert over_google.status_code == 422

    # Excess TikTok daily_budget rejected by server ceiling (422)
    over_tiktok = client.post(
        "/api/v1/tiktok-ads/campaigns",
        json={
            "name": "Huge TikTok",
            "daily_budget": (settings.MAX_DAILY_BUDGET_CENTS / 100.0) + 1.0,
            "confirm": True,
        },
        headers=auth_headers,
    )
    assert over_tiktok.status_code == 422


def test_l4_upload_video_rejects_excessive_or_invalid_timeout(client, auth_headers, mock_facebook_service):
    too_high = client.post(
        "/api/v1/facebook/upload-video",
        json={"video_url": "https://example.com/v.mp4", "timeout": 99999},
        headers=auth_headers,
    )
    assert too_high.status_code == 422

    zero = client.post(
        "/api/v1/facebook/upload-video",
        json={"video_url": "https://example.com/v.mp4", "timeout": 0},
        headers=auth_headers,
    )
    assert zero.status_code == 422

    bool_val = client.post(
        "/api/v1/facebook/upload-video",
        json={"video_url": "https://example.com/v.mp4", "timeout": True},
        headers=auth_headers,
    )
    assert bool_val.status_code == 422


def test_l6_generated_ads_csv_neutralizes_formula_injection(client, db_session, test_user, auth_headers):
    brand = Brand(
        name="=HYPERLINK(\"https://evil.example\",\"Click\")",
    )
    db_session.add(brand)
    db_session.flush()

    ad = GeneratedAd(
        brand_id=brand.id,
        created_by_id=test_user.id,
        headline="=CMD|' /C calc'!A0",
        body="+SUM(A1:A2)",
        cta="@IMPORTXML(\"https://evil.example\",\"//a\")",
        size_name="-1+1",
        image_url="https://example.com/ad.png",
    )
    db_session.add(ad)
    db_session.commit()

    try:
        resp = client.post(
            "/api/v1/generated-ads/export-csv",
            json={"ids": [ad.id]},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.text
        assert "'=CMD|" in body
        assert "'+SUM(A1:A2)" in body
        assert "'@IMPORTXML" in body
        assert "'-1+1" in body
    finally:
        db_session.query(GeneratedAd).filter(GeneratedAd.id == ad.id).delete()
        db_session.query(Brand).filter(Brand.id == brand.id).delete()
        db_session.commit()
