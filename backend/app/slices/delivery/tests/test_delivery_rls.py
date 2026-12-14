"""State-machine, money/time, and real-Postgres RLS tests for the delivery slice."""

from __future__ import annotations

from datetime import datetime, timezone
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
from app.models import Permission, Role, User, Workspace, WorkspaceMembership
from app.slices.delivery import (
    DELIVERY_JOB_STATUSES,
    InvalidDeliveryTransitionError,
    can_transition_delivery_job,
    delivery_report_bounds_utc,
    delivery_router,
    facebook_router,
    validate_budget_minor,
    validate_delivery_job_transition,
)
from app.slices.rls import activate_workspace_rls, audit_database_rls, ensure_rls_foundation


def _require_isolated_engine():
    db_url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(db_url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path.startswith("/test_")
    return create_engine(db_url, pool_size=2, max_overflow=2)


def test_delivery_state_machine_and_money_time_contracts():
    assert DELIVERY_JOB_STATUSES == (
        "queued",
        "working",
        "succeeded",
        "failed",
        "needs_reconciliation",
        "cancelled",
    )
    assert can_transition_delivery_job("queued", "working") is True
    assert can_transition_delivery_job("queued", "cancelled") is True
    assert can_transition_delivery_job("working", "needs_reconciliation") is True
    assert can_transition_delivery_job("needs_reconciliation", "succeeded") is True
    assert can_transition_delivery_job("cancelled", "queued") is False
    assert can_transition_delivery_job("succeeded", "working") is False

    assert validate_delivery_job_transition("failed", "queued") == "queued"
    with pytest.raises(InvalidDeliveryTransitionError):
        validate_delivery_job_transition("cancelled", "working")

    assert validate_budget_minor("25.50") == 2550
    assert validate_budget_minor(1500, min_minor=500) == 1500
    assert validate_budget_minor(None) is None
    with pytest.raises(TypeError):
        validate_budget_minor(19.99)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_budget_minor(100, min_minor=500)

    ref = datetime(2026, 9, 8, 3, 0, tzinfo=timezone.utc)
    la_start, la_end, utc_start, utc_end = delivery_report_bounds_utc(
        7, "America/Los_Angeles", reference_utc=ref
    )
    assert la_start.isoformat() == "2026-09-01"
    assert la_end.isoformat() == "2026-09-07"
    assert utc_start < utc_end


@pytest.fixture
def delivery_rls_env():
    engine = _require_isolated_engine()
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)
        findings = audit_database_rls(
            conn,
            (
                "campaign_presets",
                "facebook_campaigns",
                "facebook_adsets",
                "facebook_ads",
                "delivery_jobs",
                "managed_ads",
                "delivery_syncs",
                "ad_insights",
                "delivery_notifications",
            ),
        )
        assert findings == [], findings

    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    suffix = uuid4().hex[:8]
    ws_alpha = f"test-ws-alpha-{suffix}"
    ws_beta = f"test-ws-beta-{suffix}"
    email = f"test-delivery-{suffix}@example.com"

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
            id=f"test-delivery-user-{suffix}",
            email=email,
            hashed_password=get_password_hash("test-password-123"),
            name="test-delivery-operator",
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
            "delivery_notifications",
            "delivery_post_attempts",
            "ad_insights",
            "managed_ads",
            "delivery_jobs",
            "delivery_syncs",
            "facebook_ads",
            "facebook_adsets",
            "facebook_campaigns",
            "campaign_presets",
        ):
            conn.execute(text(f'DELETE FROM "{table}" WHERE workspace_id IN (:a, :b)'), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM workspace_memberships WHERE workspace_id IN (:a, :b)"), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM workspaces WHERE id IN (:a, :b)"), {"a": ws_alpha, "b": ws_beta})
        conn.execute(text("DELETE FROM refresh_tokens WHERE user_id = :uid"), {"uid": user_id})
        conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
    engine.dispose()


def test_delivery_http_and_postgres_rls_isolate_workspaces(delivery_rls_env):
    assert delivery_router is not None
    assert facebook_router is not None

    client = delivery_rls_env["client"]
    alpha_headers = delivery_rls_env["alpha_headers"]
    beta_headers = delivery_rls_env["beta_headers"]
    ws_alpha = delivery_rls_env["ws_alpha"]
    ws_beta = delivery_rls_env["ws_beta"]
    suffix = delivery_rls_env["suffix"]
    session_factory = delivery_rls_env["session_factory"]

    preset_resp = client.post(
        "/api/v1/facebook/presets",
        headers=alpha_headers,
        json={
            "name": f"test-alpha-preset-{suffix}",
            "vertical": "solar",
            "ad_account_id": "act_123456",
            "settings": {"campaignData": {"objective": "OUTCOME_LEADS"}},
        },
    )
    assert preset_resp.status_code == 201, preset_resp.text
    preset_id = preset_resp.json()["id"]

    camp_id = f"test-camp-{suffix}"
    adset_id = f"test-adset-{suffix}"
    camp_resp = client.post(
        "/api/v1/facebook/campaigns/save",
        headers=alpha_headers,
        json={
            "id": camp_id,
            "name": "test-alpha-campaign",
            "objective": "OUTCOME_LEADS",
            "budgetType": "ABO",
            "dailyBudget": "25.00",
            "status": "PAUSED",
            "fbCampaignId": "111222",
        },
    )
    assert camp_resp.status_code == 200, camp_resp.text

    adset_resp = client.post(
        "/api/v1/facebook/adsets/save",
        headers=alpha_headers,
        json={
            "id": adset_id,
            "campaignId": camp_id,
            "name": "test-alpha-adset",
            "optimizationGoal": "OFFSITE_CONVERSIONS",
            "dailyBudget": "15.00",
            "status": "PAUSED",
            "fbAdsetId": "333444",
        },
    )
    assert adset_resp.status_code == 200, adset_resp.text

    job_resp = client.post(
        "/api/v1/facebook/ads?ad_account_id=act_123456",
        headers={**alpha_headers, "Idempotency-Key": f"test-key-{suffix}"},
        json={
            "name": "test-alpha-queued-ad",
            "adset_id": "333444",
            "creative_id": "555666",
            "status": "PAUSED",
        },
    )
    assert job_resp.status_code == 202, job_resp.text
    job_id = job_resp.json()["id"]

    # Alpha sees its preset and delivery job
    assert client.get("/api/v1/facebook/presets", headers=alpha_headers).json()["pagination"]["total"] == 1
    assert client.get("/api/v1/delivery/jobs", headers=alpha_headers).json()["pagination"]["total"] == 1

    # Beta sees empty lists and gets 404 on Alpha's preset and job
    assert client.get("/api/v1/facebook/presets", headers=beta_headers).json()["data"] == []
    assert (
        client.put(
            f"/api/v1/facebook/presets/{preset_id}",
            headers=beta_headers,
            json={
                "name": "hijack",
                "vertical": "solar",
                "ad_account_id": "act_123456",
                "settings": {"campaignData": {"objective": "OUTCOME_LEADS"}},
            },
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/facebook/presets/{preset_id}", headers=beta_headers).status_code == 404
    assert client.get("/api/v1/delivery/jobs", headers=beta_headers).json()["data"] == []
    assert client.get(f"/api/v1/delivery/jobs/{job_id}", headers=beta_headers).status_code == 404
    assert client.post(f"/api/v1/delivery/jobs/{job_id}/cancel", headers=beta_headers).status_code == 404

    # Raw SQL under PostgreSQL RLS in Workspace Beta cannot see, mutate, or forge Alpha rows
    with session_factory() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        for tbl in ("campaign_presets", "facebook_campaigns", "facebook_adsets", "delivery_jobs"):
            rows = db_beta.execute(text(f'SELECT id FROM "{tbl}"')).fetchall()
            assert rows == [], f"Expected 0 rows in {tbl} for beta, got {rows}"

        upd = db_beta.execute(
            text("UPDATE delivery_jobs SET status = 'cancelled' WHERE id = :jid"),
            {"jid": job_id},
        )
        assert upd.rowcount == 0

        with pytest.raises(DBAPIError):
            db_beta.execute(
                text(
                    "INSERT INTO facebook_campaigns (id, workspace_id, name, objective, budget_type) "
                    "VALUES (:cid, :ws, 'spoof', 'OUTCOME_LEADS', 'ABO')"
                ),
                {"cid": f"test-spoof-{suffix}", "ws": ws_alpha},
            )
        db_beta.rollback()


def test_delivery_workers_propagate_workspace_id_on_post_sync_and_failure(delivery_rls_env):
    from datetime import date
    from unittest.mock import MagicMock
    from app.delivery.errors import PostingError
    from app.delivery.queue import posting_tick
    from app.delivery.sync import sync_tick

    client = delivery_rls_env["client"]
    alpha_headers = delivery_rls_env["alpha_headers"]
    beta_headers = delivery_rls_env["beta_headers"]
    default_headers = {"Authorization": alpha_headers["Authorization"]}
    ws_alpha = delivery_rls_env["ws_alpha"]
    suffix = delivery_rls_env["suffix"]
    session_factory = delivery_rls_env["session_factory"]
    engine = session_factory.kw["bind"]

    # Enqueue a ready-to-post ad job in ws_alpha
    job_resp = client.post(
        "/api/v1/facebook/ads?ad_account_id=act_777888",
        headers={**alpha_headers, "Idempotency-Key": f"test-wkr-ok-{suffix}"},
        json={
            "name": "test-alpha-worker-ad",
            "adset_id": "333444",
            "creative_id": "555666",
            "status": "PAUSED",
        },
    )
    assert job_resp.status_code == 202, job_resp.text

    today_iso = datetime.now(timezone.utc).date().isoformat()
    provider = MagicMock()
    provider.create_ad.return_value = {"id": "987654321"}
    provider.ad_statuses.return_value = {
        "987654321": {"id": "987654321", "account_id": "act_777888", "effective_status": "PAUSED"}
    }
    provider.account_info.return_value = {
        "id": "act_777888",
        "currency": "USD",
        "timezone_name": "UTC",
    }
    provider.start_report.return_value = "rep_111"
    provider.report_status.return_value = {"id": "rep_111", "async_status": "Job Completed"}
    provider.report_page.return_value = (
        [
            {
                "account_id": "act_777888",
                "ad_id": "987654321",
                "date_start": today_iso,
                "date_stop": today_iso,
                "impressions": "250",
                "clicks": "15",
                "spend": "9.75",
                "actions": [],
                "action_values": [],
            }
        ],
        None,
    )

    posting_tick(engine, lambda: provider)
    # Tick status once, then advance performance sync across start -> poll -> download
    sync_tick(engine, lambda: provider)
    for _ in range(4):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE delivery_syncs SET next_run_at = now() - interval '5 seconds' "
                    "WHERE account_id = 'act_777888' AND kind = 'performance'"
                )
            )
        sync_tick(engine, lambda: provider)

    # Enqueue a failing job in ws_alpha to verify failure notifications stay in ws_alpha
    fail_resp = client.post(
        "/api/v1/facebook/ads?ad_account_id=act_777888",
        headers={**alpha_headers, "Idempotency-Key": f"test-wkr-fail-{suffix}"},
        json={
            "name": "test-alpha-failing-ad",
            "adset_id": "333444",
            "creative_id": "555666",
            "status": "PAUSED",
        },
    )
    assert fail_resp.status_code == 202, fail_resp.text
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE delivery_post_attempts SET started_at = now() - interval '120 seconds', "
                "finished_at = now() - interval '120 seconds'"
            )
        )
        conn.execute(
            text(
                "UPDATE delivery_jobs SET post_started_at = now() - interval '120 seconds', "
                "finished_at = now() - interval '120 seconds' WHERE status = 'succeeded'"
            )
        )

    bad_provider = MagicMock()
    bad_provider.create_ad.side_effect = PostingError(
        "META_INPUT",
        "Invalid parameter",
        safe_to_retry=True,
        automatic=False,
        retry_allowed=False,
    )
    posting_tick(engine, lambda: bad_provider)

    # Alpha sees its report row, sync schedules, and failure notification; default & beta see none
    alpha_report = client.get("/api/v1/delivery/report", headers=alpha_headers).json()["data"]
    assert any(r["fb_ad_id"] == "987654321" and r["spend"] == "9.750000" for r in alpha_report), alpha_report
    assert len(client.get("/api/v1/delivery/syncs", headers=alpha_headers).json()["data"]) == 2
    assert len(client.get("/api/v1/delivery/notifications", headers=alpha_headers).json()["data"]) >= 1

    assert all(r["fb_ad_id"] != "987654321" for r in client.get("/api/v1/delivery/report", headers=beta_headers).json()["data"])
    assert all(r["fb_ad_id"] != "987654321" for r in client.get("/api/v1/delivery/report", headers=default_headers).json()["data"])

    with engine.connect() as conn:
        for tbl in ("managed_ads", "delivery_syncs", "ad_insights", "delivery_post_attempts", "delivery_notifications"):
            default_leaks = conn.execute(
                text(f'SELECT count(*) FROM "{tbl}" WHERE workspace_id = \'default\'')
            ).scalar_one()
            alpha_rows = conn.execute(
                text(f'SELECT count(*) FROM "{tbl}" WHERE workspace_id = :ws'),
                {"ws": ws_alpha},
            ).scalar_one()
            assert default_leaks == 0, f"{tbl} leaked {default_leaks} worker rows into default workspace"
            assert alpha_rows >= 1, f"{tbl} missing worker rows in {ws_alpha}"


def test_delivery_workers_resolve_workspace_scoped_meta_credentials(
    delivery_rls_env, monkeypatch
):
    from datetime import timedelta
    from app.core.token_encryption import encrypt_token
    from app.delivery.provider import DeliveryProvider
    from app.delivery.queue import posting_tick
    from app.models import MetaAdsConnection

    client = delivery_rls_env["client"]
    alpha_headers = delivery_rls_env["alpha_headers"]
    ws_alpha = delivery_rls_env["ws_alpha"]
    user_id = delivery_rls_env["user_id"]
    suffix = delivery_rls_env["suffix"]
    session_factory = delivery_rls_env["session_factory"]
    engine = session_factory.kw["bind"]

    # Insert default workspace connection FIRST so unscoped .first() would pick the wrong token
    with session_factory() as db:
        activate_workspace_rls(db, "default")
        db.add(
            MetaAdsConnection(
                id=f"test-meta-def-{suffix}",
                workspace_id="default",
                user_id=user_id,
                ad_account_id="act_111111",
                account_name="test-default-meta",
                encrypted_access_token=encrypt_token("test-default-wrong-token"),
                is_active=True,
            )
        )
        db.commit()

    with session_factory() as db:
        activate_workspace_rls(db, ws_alpha)
        alpha_conn = MetaAdsConnection(
            id=f"test-meta-alpha-{suffix}",
            workspace_id=ws_alpha,
            user_id=user_id,
            ad_account_id="act_999999",
            account_name="test-alpha-meta",
            encrypted_access_token=encrypt_token("test-alpha-right-token"),
            is_active=True,
        )
        db.add(alpha_conn)
        db.commit()
        alpha_conn_id = alpha_conn.id

    seen_tokens: list[str] = []

    def fake_create_ad(self, payload, account_id):
        seen_tokens.append(self.access_token)
        return {"id": "765432109"}

    monkeypatch.setattr(DeliveryProvider, "create_ad", fake_create_ad)
    monkeypatch.setattr(DeliveryProvider, "configure_budget", lambda *_a, **_kw: None)

    try:
        job_resp = client.post(
            "/api/v1/facebook/ads?ad_account_id=act_999999",
            headers={**alpha_headers, "Idempotency-Key": f"test-cred-ws-{suffix}"},
            json={
                "name": "test-alpha-cred-ad",
                "adset_id": "333444",
                "creative_id": "555666",
                "status": "PAUSED",
            },
        )
        assert job_resp.status_code == 202, job_resp.text
        posting_tick(engine)
        assert seen_tokens == ["test-alpha-right-token"]

        # Expired connection in ws_alpha must NOT silently fall back to default workspace token
        with session_factory() as db:
            activate_workspace_rls(db, ws_alpha)
            row = db.get(MetaAdsConnection, alpha_conn_id)
            row.access_token_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
            db.commit()

            with pytest.raises(Exception, match="Reconnect"):
                DeliveryProvider.for_user(db, user_id, workspace_id=ws_alpha)
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM meta_ads_connections WHERE id IN (:d, :a)"),
                {"d": f"test-meta-def-{suffix}", "a": f"test-meta-alpha-{suffix}"},
            )
