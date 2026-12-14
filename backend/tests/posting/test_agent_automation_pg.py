"""PostgreSQL integration tests for Agent Automation API locking, backfill, filters, and tenancy."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.analytics.models import AnalyticsAudit
from app.analytics.reporting import observations
from app.analytics.schemas import PatternConfig
from app.api.v1 import google_ads as google_ads_api
from app.api.v1 import tiktok_ads as tiktok_ads_api
from app.core.security import create_access_token
from app.core.token_encryption import encrypt_token
from app.creatives.models import CreativeAsset
from app.database import get_db
from app.delivery import api as delivery_api
from app.delivery.models import (
    AdInsight,
    DeliveryJob,
    DeliveryMutation,
    DeliverySync,
    ManagedAd,
)
from app.delivery.queue import get_settings, persist_ad, utcnow
from app.delivery.sync import import_performance
from app.main import app as main_app
from app.models import ApiKey, GoogleAdsConnection, TikTokAdsConnection, User


def _client_with_sessions(sessions):
    def _override_db():
        with sessions() as db:
            yield db

    main_app.dependency_overrides[get_db] = _override_db
    return TestClient(main_app)


def _auth_header(user_id: str) -> dict[str, str]:
    token = create_access_token({"sub": user_id})
    return {"Authorization": f"Bearer {token}"}


def test_pg_tag_filter_patch_snapshot_immutability_and_report_filters(
    sessions, buyer, monkeypatch
):
    asset1_id = "550e8400-e29b-41d4-a716-446655440011"
    asset2_id = "550e8400-e29b-41d4-a716-446655440012"
    with sessions() as db:
        db.add_all(
            [
                CreativeAsset(
                    id=asset1_id,
                    source_type="external_upload",
                    created_by_id=buyer.id,
                    name="Winner Hook",
                    media_url="https://cdn.example.com/a1.mp4",
                    media_type="video",
                    analysis_status="ready",
                    metadata_values={"visual_style": "ugc"},
                    custom_tags={"lr_ad_id": "lr_001", "angle_id": "speed_to_lead"},
                    metadata_revision=1,
                ),
                CreativeAsset(
                    id=asset2_id,
                    source_type="external_upload",
                    created_by_id=buyer.id,
                    name="Other Hook",
                    media_url="https://cdn.example.com/a2.mp4",
                    media_type="video",
                    analysis_status="ready",
                    metadata_values={"visual_style": "founder"},
                    custom_tags={"lr_ad_id": "lr_002", "angle_id": "margin"},
                    metadata_revision=1,
                ),
            ]
        )
        db.commit()

    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.ad_status.return_value = {
        "id": "120214567890123",
        "name": "Adopted Winner",
        "account_id": "1984304298817094",
        "adset_id": "120214567890000",
        "effective_status": "ACTIVE",
        "creative": {"id": "120214567890999"},
        "metadata": {"type": "ad"},
    }
    monkeypatch.setattr(
        delivery_api.DeliveryProvider,
        "for_user",
        classmethod(lambda cls, d, u: provider),
    )

    try:
        client = _client_with_sessions(sessions)
        headers = _auth_header(buyer.id)

        # Real PostgreSQL JSON ->> tag_key/tag_value filter returns exact match only
        r_tag = client.get(
            "/api/v1/creatives?tag_key=lr_ad_id&tag_value=lr_001", headers=headers
        )
        assert r_tag.status_code == 200
        body = r_tag.json()
        assert body["pagination"]["total"] == 1
        assert len(body["data"]) == 1
        assert body["data"][0]["id"] == asset1_id

        # Adopt external ad linked to asset1
        r_adopt = client.post(
            "/api/v1/delivery/managed-ads/adopt",
            headers=headers,
            json={
                "account_id": "act_1984304298817094",
                "fb_ad_id": "120214567890123",
                "creative_asset_id": asset1_id,
            },
        )
        assert r_adopt.status_code == 200
        adopted_id = r_adopt.json()["id"]
        assert r_adopt.json()["creative_snapshot"]["custom_tags"]["angle_id"] == "speed_to_lead"

        # PATCH /creatives/{id} updates asset tags but preserves frozen ManagedAd snapshot
        r_patch = client.patch(
            f"/api/v1/creatives/{asset1_id}",
            headers=headers,
            json={"expected_revision": 1, "custom_tags": {"angle_id": "mutated_after_adopt"}},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["custom_tags"] == {"angle_id": "mutated_after_adopt"}

        with sessions() as db:
            adopted_row = db.get(ManagedAd, adopted_id)
            assert adopted_row.creative_snapshot["custom_tags"]["angle_id"] == "speed_to_lead"

            # Add a second queue-launched ad + insights for both to verify /report filters & attribution
            job = DeliveryJob(
                id="job-report-1",
                request_key="req-report-1",
                request_hash="h" * 64,
                owner_id=buyer.id,
                account_id="act_2222222222",
                name="Queued Report Ad",
                kind="launch",
                payload={},
                status="succeeded",
                stage="complete",
            )
            db.add(job)
            db.flush()
            queued = ManagedAd(
                id="mad-report-queued",
                job_id=job.id,
                source_kind="delivery_queue",
                owner_id=buyer.id,
                account_id="act_2222222222",
                fb_ad_id="555000111",
                fb_adset_id="555000000",
                fb_creative_id="555000999",
                name="Queued Report Ad",
                creative_asset_id=asset2_id,
                creative_snapshot={"asset_id": asset2_id, "media_type": "video"},
            )
            db.add(queued)
            db.flush()
            today = utcnow().date()
            db.add_all(
                [
                    AdInsight(
                        managed_ad_id=adopted_id,
                        report_date=today,
                        dataset="daily:7d_click,1d_view:conversion_time:no_breakdowns:v1",
                        currency="USD",
                        account_timezone="UTC",
                        impressions=1000,
                        clicks=40,
                        spend=Decimal("25.00"),
                        actions=[],
                        action_values=[],
                        imported_at=utcnow(),
                    ),
                    AdInsight(
                        managed_ad_id=queued.id,
                        report_date=today,
                        dataset="daily:7d_click,1d_view:conversion_time:no_breakdowns:v1",
                        currency="USD",
                        account_timezone="UTC",
                        impressions=500,
                        clicks=10,
                        spend=Decimal("10.00"),
                        actions=[],
                        action_values=[],
                        imported_at=utcnow(),
                    ),
                ]
            )
            db.commit()

        # Filter /delivery/report by account_id + fb_ad_id
        r_rep = client.get(
            "/api/v1/delivery/report?account_id=1984304298817094&fb_ad_id=120214567890123",
            headers=headers,
        )
        assert r_rep.status_code == 200
        rep = r_rep.json()
        assert rep["pagination"]["total"] == 1
        row = rep["data"][0]
        assert row["fb_ad_id"] == "120214567890123"
        assert row["launched_by_id"] is None
        assert row["launched_by_name"] is None

        # Queue-launched ad retains launched_by_id
        r_rep_q = client.get(
            "/api/v1/delivery/report?account_id=act_2222222222&fb_ad_id=555000111",
            headers=headers,
        )
        assert r_rep_q.status_code == 200
        assert r_rep_q.json()["data"][0]["launched_by_id"] == buyer.id

        # Analytics reporting emits linked_by_id and leaves launched_by_id=None for adopted ad
        with sessions() as db:
            obs = observations(
                db,
                buyer,
                PatternConfig(days=7),
                platform="meta",
                account_id="act_1984304298817094",
            )
            assert len(obs) == 1
            assert obs[0]["linked_by_id"] == buyer.id
            assert obs[0]["launched_by_id"] is None
    finally:
        main_app.dependency_overrides.clear()


def test_pg_adoption_guaranteed_35d_backfill_and_failed_sync_safety(
    sessions, buyer, monkeypatch
):
    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.ad_status.return_value = {
        "id": "120214567890333",
        "name": "Backfill Ad",
        "account_id": "1984304298817094",
        "adset_id": "120214567890000",
        "effective_status": "ACTIVE",
        "creative": {"id": "120214567890999"},
        "metadata": {"type": "ad"},
    }
    monkeypatch.setattr(
        delivery_api.DeliveryProvider,
        "for_user",
        classmethod(lambda cls, d, u: provider),
    )

    # Seed a recently reconciled performance sync (1 hour ago) + short reconcile_days=7
    now_ts = utcnow()
    with sessions() as db:
        settings = get_settings(db)
        settings.reconcile_days = 7
        db.add(
            DeliverySync(
                owner_id=buyer.id,
                account_id="act_1984304298817094",
                kind="performance",
                status="idle",
                failures=0,
                next_run_at=now_ts + timedelta(hours=3),
                last_reconciled_at=now_ts - timedelta(hours=1),
            )
        )
        db.commit()

    try:
        client = _client_with_sessions(sessions)
        r = client.post(
            "/api/v1/delivery/managed-ads/adopt",
            headers=_auth_header(buyer.id),
            json={"account_id": "act_1984304298817094", "fb_ad_id": "120214567890333"},
        )
        assert r.status_code == 200
        assert r.json()["adopted"] is True

        # Run import_performance and assert requested window spans >= 35 days despite recent reconcile & short reconcile_days
        captured_windows = []

        class StubSyncProvider:
            def account_info(self, account_id):
                return {"id": account_id, "currency": "USD", "timezone_name": "UTC"}

            def start_report(self, account_id, since, until):
                captured_windows.append((since, until))
                return "999001"

            def report_status(self, report_id):
                return {"id": report_id, "async_status": "Job Completed"}

            def report_page(self, report_id, cursor=None):
                return (
                    [
                        {
                            "account_id": "1984304298817094",
                            "ad_id": "120214567890333",
                            "date_start": captured_windows[-1][0].isoformat(),
                            "date_stop": captured_windows[-1][0].isoformat(),
                            "impressions": "100",
                            "clicks": "5",
                            "spend": "2.50",
                            "actions": [],
                            "action_values": [],
                        }
                    ],
                    None,
                )

        with sessions() as db:
            settings = get_settings(db)
            sync = db.scalar(
                select(DeliverySync).where(
                    DeliverySync.owner_id == buyer.id,
                    DeliverySync.account_id == "act_1984304298817094",
                    DeliverySync.kind == "performance",
                )
            )
            sync.run_started_at = utcnow()
            ads = db.scalars(select(ManagedAd)).all()
            sp = StubSyncProvider()
            assert import_performance(db, sp, sync, ads, settings) is False
            assert (captured_windows[-1][1] - captured_windows[-1][0]).days >= 34
            assert import_performance(db, sp, sync, ads, settings) is False
            outcome = import_performance(db, sp, sync, ads, settings)
            assert outcome == "complete"
            assert sync.backfill_since is None
            assert db.scalar(select(AdInsight)) is not None

            # In-flight report started BEFORE a new adoption must NOT clear backfill_since
            prior_start = utcnow() - timedelta(minutes=5)
            sync.report_state = dict(
                id="999002",
                phase="download",
                since=(utcnow().date() - timedelta(days=1)).isoformat(),
                until=utcnow().date().isoformat(),
                started_at=prior_start.isoformat(),
                currency="USD",
                timezone="UTC",
                wide=False,
                ad_ids=[ad.id for ad in ads],
                cursor=None,
                seen_cursors=[],
                pages=0,
            )
            sync.backfill_since = utcnow().date() - timedelta(days=34)
            sync.backfill_requested_at = utcnow()
            captured_windows.append((utcnow().date() - timedelta(days=1), utcnow().date()))
            inflight_outcome = import_performance(db, sp, sync, ads, settings)
            assert inflight_outcome == "catch_up"
            assert sync.backfill_since is not None

            # Mark sync failed; re-adopting must NOT reset failed sync or zero failures
            sync.status = "failed"
            sync.failures = 4
            sync.error_message = "permanent failure"
            db.commit()

        r_readopt = client.post(
            "/api/v1/delivery/managed-ads/adopt",
            headers=_auth_header(buyer.id),
            json={"account_id": "act_1984304298817094", "fb_ad_id": "120214567890333"},
        )
        assert r_readopt.status_code == 200
        assert r_readopt.json()["adopted"] is False
        with sessions() as db:
            sync = db.scalar(
                select(DeliverySync).where(
                    DeliverySync.owner_id == buyer.id,
                    DeliverySync.account_id == "act_1984304298817094",
                    DeliverySync.kind == "performance",
                )
            )
            assert sync.status == "failed"
            assert sync.failures == 4
    finally:
        main_app.dependency_overrides.clear()


def test_pg_concurrent_adoption_and_queue_persist_ad_claim(
    sessions, buyer, monkeypatch
):
    provider = Mock()
    provider.ad_account_id = "act_1984304298817094"
    provider.ad_status.return_value = {
        "id": "120214567890777",
        "name": "Concurrent Ad",
        "account_id": "1984304298817094",
        "adset_id": "120214567890000",
        "effective_status": "ACTIVE",
        "creative": {"id": "120214567890999"},
        "metadata": {"type": "ad"},
    }
    monkeypatch.setattr(
        delivery_api.DeliveryProvider,
        "for_user",
        classmethod(lambda cls, d, u: provider),
    )

    try:
        headers = _auth_header(buyer.id)
        barrier = threading.Barrier(2)

        def _do_adopt():
            client = _client_with_sessions(sessions)
            barrier.wait(timeout=5)
            return client.post(
                "/api/v1/delivery/managed-ads/adopt",
                headers=headers,
                json={"account_id": "act_1984304298817094", "fb_ad_id": "120214567890777"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_do_adopt)
            f2 = pool.submit(_do_adopt)
            r1, r2 = f1.result(), f2.result()

        assert r1.status_code == 200
        assert r2.status_code == 200
        assert sorted([r1.json()["adopted"], r2.json()["adopted"]]) == [False, True]

        with sessions() as db:
            audits = db.scalars(
                select(AnalyticsAudit).where(AnalyticsAudit.action == "meta_ad_adopted")
            ).all()
            assert len(audits) == 1

            # Now simulate stuck DeliveryJob reconciling the same fb_ad_id via persist_ad
            job = DeliveryJob(
                id="job-reconcile-claim",
                request_key="req-reconcile-claim",
                request_hash="c" * 64,
                owner_id=buyer.id,
                account_id="act_1984304298817094",
                name="Concurrent Ad",
                kind="ad",
                payload={"adset_id": "120214567890000", "creative_id": "120214567890999"},
                results={},
                status="needs_reconciliation",
                stage="ad",
                creative_snapshot={"asset_id": "from-launch"},
            )
            db.add(job)
            db.commit()

            persist_ad(db, job, "120214567890777")
            claimed = db.scalar(
                select(ManagedAd).where(
                    ManagedAd.account_id == "act_1984304298817094",
                    ManagedAd.fb_ad_id == "120214567890777",
                )
            )
            assert claimed.job_id == job.id
            assert claimed.source_kind == "delivery_queue"
            assert claimed.creative_snapshot == {"asset_id": "from-launch"}
    finally:
        main_app.dependency_overrides.clear()


def test_pg_concurrent_replay_per_object_budget_lock_and_isolated_refresh(
    sessions, buyer, monkeypatch
):
    current_budget = {"value": 10000}
    write_calls = []

    class SlowBudgetProvider:
        ad_account_id = "act_1984304298817094"

        def get_meta_object(self, object_id, fields, *, include_metadata=True):
            return {
                "id": object_id,
                "account_id": "1984304298817094",
                "daily_budget": str(current_budget["value"]),
                "optimization_goal": "OFFSITE_CONVERSIONS",
                "metadata": {"type": "adset"},
            }

        def account_budget_info(self, account_id):
            return {"id": account_id, "currency": "USD", "min_daily_budget": 1000}

        def update_meta_object(self, object_id, params):
            time.sleep(0.15)
            write_calls.append(int(params["daily_budget"]))
            current_budget["value"] = int(params["daily_budget"])
            return {"success": True}

    monkeypatch.setattr(
        delivery_api.DeliveryProvider,
        "for_user",
        classmethod(lambda cls, d, u: SlowBudgetProvider()),
    )

    try:
        headers = _auth_header(buyer.id)

        # 1. Two concurrent identical request_key calls -> 1 write + 1 replay
        barrier_same = threading.Barrier(2)

        def _same_key():
            client = _client_with_sessions(sessions)
            barrier_same.wait(timeout=5)
            return client.patch(
                "/api/v1/delivery/meta/adsets/555555/budget",
                headers=headers,
                json={
                    "account_id": "act_1984304298817094",
                    "daily_budget_minor": 12000,
                    "request_key": "pg-concurrent-same-key",
                    "reason": "Concurrent replay test",
                },
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_same_key)
            f2 = pool.submit(_same_key)
            r1, r2 = f1.result(), f2.result()

        assert r1.status_code == 200 and r2.status_code == 200
        assert sorted([r1.json()["replayed"], r2.json()["replayed"]]) == [False, True]
        assert len(write_calls) == 1

        # 2. Two concurrent DISTINCT keys on same adset (10000 -> 5000 and 15000):
        #    Per-object lock serializes them so the second evaluates against the first's result!
        current_budget["value"] = 10000
        write_calls.clear()
        barrier_diff = threading.Barrier(2)

        def _distinct_key(amount, key):
            client = _client_with_sessions(sessions)
            barrier_diff.wait(timeout=5)
            return client.patch(
                "/api/v1/delivery/meta/adsets/555555/budget",
                headers=headers,
                json={
                    "account_id": "act_1984304298817094",
                    "daily_budget_minor": amount,
                    "request_key": key,
                    "reason": f"Set {amount}",
                },
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(_distinct_key, 5000, "pg-diff-key-a")
            fb = pool.submit(_distinct_key, 15000, "pg-diff-key-b")
            ra, rb = fa.result(), fb.result()

        statuses = sorted([ra.status_code, rb.status_code])
        assert statuses == [200, 422]
        rejected = ra if ra.status_code == 422 else rb
        assert rejected.json()["error"]["code"] == "BUDGET_DELTA_EXCEEDS_GUARDRAIL"
        assert len(write_calls) == 1

        # 3. Verify Google isolated token refresh preserves caller's pg_advisory_xact_lock
        import asyncio
        from app.services import google_ads_service
        from app.delivery.mutations import lock_mutation_key

        monkeypatch.setattr(
            type(google_ads_service.settings),
            "google_ads_enabled",
            property(lambda self: True),
        )
        monkeypatch.setattr(
            google_ads_service,
            "refresh_access_token",
            AsyncMock(return_value={"access_token": "fresh-tok", "expires_in": 3600}),
        )
        with sessions() as db:
            conn = GoogleAdsConnection(
                id="gconn-iso-1",
                user_id=buyer.id,
                customer_id="1234567890",
                encrypted_refresh_token=encrypt_token("refresh-123"),
                encrypted_access_token=None,
                access_token_expires_at=None,
                is_active=True,
            )
            db.add(conn)
            db.commit()

            lock_mutation_key(db, buyer.id, "iso-lock-key")
            locks_before = db.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() AND locktype = 'advisory'"
                )
            )
            assert locks_before >= 1

            tok = asyncio.run(
                google_ads_service.get_valid_access_token(db, conn, isolate_commit=True)
            )
            assert tok == "fresh-tok"

            # Advisory lock MUST still be held on `db` because refresh committed in an isolated session!
            locks_after = db.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() AND locktype = 'advisory'"
                )
            )
            assert locks_after >= 1
            db.commit()
    finally:
        main_app.dependency_overrides.clear()


def test_pg_auth_readonly_api_key_and_cross_owner_tenancy(sessions, buyer, monkeypatch):
    raw_ro_key = "bw_live_readonly_test_key_0000000001"
    with sessions() as db:
        viewer = User(
            id="test-viewer-no-write",
            email="viewer@example.com",
            name="Viewer",
            hashed_password="unused",
            is_active=True,
            is_superuser=False,
        )
        buyer2 = User(
            id="test-buyer-2",
            email="buyer2@example.com",
            name="Buyer Two",
            hashed_password="unused",
            is_active=True,
            is_superuser=False,
        )
        db.add_all([viewer, buyer2])
        db.flush()

        # Read-only API key owned by superuser buyer (has platform:read, NOT platform:write)
        db.add(
            ApiKey(
                id="key-ro-1",
                name="Read Only Key",
                key_prefix=raw_ro_key[:12],
                key_hash=hashlib.sha256(raw_ro_key.encode("utf-8")).hexdigest(),
                scopes=["platform:read"],
                created_by_user_id=buyer.id,
                expires_at=utcnow() + timedelta(days=7),
            )
        )
        db.add(
            ManagedAd(
                id="mad-owner-1",
                job_id=None,
                source_kind="external_adopted",
                owner_id=buyer.id,
                account_id="act_1984304298817094",
                fb_ad_id="999888777",
                fb_adset_id="111",
                fb_creative_id="222",
                name="Owner 1 Ad",
                binding_revision=0,
            )
        )
        db.add(
            GoogleAdsConnection(
                id="gconn-owner-1",
                user_id=buyer.id,
                customer_id="1234567890",
                encrypted_refresh_token=encrypt_token("r"),
                is_active=True,
            )
        )
        db.add(
            TikTokAdsConnection(
                id="tconn-owner-1",
                user_id=buyer.id,
                advertiser_id="777888999",
                encrypted_refresh_token=encrypt_token("r"),
                encrypted_access_token=encrypt_token("a"),
                is_active=True,
            )
        )
        db.commit()

    try:
        client = _client_with_sessions(sessions)

        # 1. Read-only API key (platform:read only) rejected with 403 on write route
        r_ro = client.post(
            "/api/v1/delivery/meta/ads/999888777/status",
            headers={"Authorization": f"Bearer {raw_ro_key}"},
            json={
                "account_id": "act_1984304298817094",
                "status": "PAUSED",
                "request_key": "ro-key-test",
                "reason": "should fail",
            },
        )
        assert r_ro.status_code == 403
        assert "error" in r_ro.json()

        # 2. User without campaigns:write rejected with 403
        r_noperm = client.post(
            "/api/v1/delivery/meta/ads/999888777/status",
            headers=_auth_header("test-viewer-no-write"),
            json={
                "account_id": "act_1984304298817094",
                "status": "PAUSED",
                "request_key": "noperm-test",
                "reason": "should fail",
            },
        )
        assert r_noperm.status_code == 403

        # 3. Cross-owner PUT /managed-ads/{id}/creative returns 404 (not 200 or 403 leak)
        monkeypatch.setattr(
            User,
            "has_permission",
            lambda self, perm: self.id in {buyer.id, "test-buyer-2"},
        )
        r_cross_link = client.put(
            "/api/v1/delivery/managed-ads/mad-owner-1/creative",
            headers=_auth_header("test-buyer-2"),
            json={"creative_asset_id": None, "expected_revision": 0},
        )
        assert r_cross_link.status_code == 404
        assert r_cross_link.json()["error"]["code"] == "NOT_FOUND"

        # 4. Cross-owner Google & TikTok accounts return 404
        r_cross_g = client.patch(
            "/api/v1/google-ads/campaigns/42/budget",
            headers=_auth_header("test-buyer-2"),
            json={
                "customer_id": "1234567890",
                "daily_budget_micros": 50_000_000,
                "request_key": "cross-g",
                "reason": "test",
            },
        )
        assert r_cross_g.status_code == 404
        assert r_cross_g.json()["error"]["code"] == "NOT_FOUND"

        r_cross_tt = client.patch(
            "/api/v1/tiktok-ads/campaigns/99/budget",
            headers=_auth_header("test-buyer-2"),
            json={
                "advertiser_id": "777888999",
                "daily_budget_minor": 5000,
                "request_key": "cross-tt",
                "reason": "test",
            },
        )
        assert r_cross_tt.status_code == 404
        assert r_cross_tt.json()["error"]["code"] == "NOT_FOUND"
    finally:
        main_app.dependency_overrides.clear()
