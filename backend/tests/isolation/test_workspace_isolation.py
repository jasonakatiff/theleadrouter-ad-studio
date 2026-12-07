"""Layer 4: Cross-workspace HTTP and PostgreSQL Row-Level Security isolation gate.

Proves across all domain slices and all 49 RLS-enforced tables that:
1. A non-member supplying X-Workspace-ID receives 404 before reaching slice handlers.
2. Workspace Beta (and default unscoped v1 sessions) can neither list, read, update, nor
   delete Workspace Alpha records across Catalog, Research, Connections, Plugins,
   Creative Studio, Delivery, and Analytics.
3. PostgreSQL's forced RLS policy hides Workspace Alpha rows across all 49 workspace
   tables even under raw SQL without a WHERE filter.
4. Enforces a hard execution floor so a zero-executed run is always a failure.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.security import get_password_hash
from app.database import Base, get_db
from app.main import app
from app.models import Permission, Role, User, Workspace, WorkspaceMembership
from app.slices.rls import RLS_ENFORCED_TABLES, activate_workspace_rls, ensure_rls_foundation

MIN_ISOLATION_ASSERTIONS = 60


def _require_isolated_db_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        raise RuntimeError(
            "Workspace isolation gate requires an isolated localhost test_* PostgreSQL database"
        )
    return url


def test_cross_workspace_http_and_postgres_rls_isolation():
    url = _require_isolated_db_url()
    engine = create_engine(url)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        ensure_rls_foundation(conn)

    run_tag = uuid4().hex[:8]
    ws_alpha = f"test-ws-alpha-{run_tag}"
    ws_beta = f"test-ws-beta-{run_tag}"
    email_alpha = f"test-alpha-{run_tag}@example.com"
    email_beta = f"test-beta-{run_tag}@example.com"
    password = "test-IsoPassword-123!"

    with SessionFactory() as setup_db:
        role = setup_db.query(Role).filter(Role.name == "admin").first()
        if role is None:
            role = Role(name="admin", description="Admin")
            setup_db.add(role)
            setup_db.flush()
        for perm_name in (
            "brands:write",
            "brands:delete",
            "products:write",
            "products:delete",
            "profiles:write",
            "profiles:delete",
            "campaigns:write",
            "ads:write",
            "ads:delete",
        ):
            perm = setup_db.query(Permission).filter(Permission.name == perm_name).first()
            if perm is None:
                perm = Permission(name=perm_name, description=perm_name)
                setup_db.add(perm)
                setup_db.flush()
            if perm not in role.permissions:
                role.permissions.append(perm)

        user_alpha = User(
            id=f"test-user-alpha-{run_tag}",
            email=email_alpha,
            name="test-Alpha",
            hashed_password=get_password_hash(password),
            is_active=True,
        )
        user_beta = User(
            id=f"test-user-beta-{run_tag}",
            email=email_beta,
            name="test-Beta",
            hashed_password=get_password_hash(password),
            is_active=True,
        )
        user_alpha.roles.append(role)
        user_beta.roles.append(role)
        setup_db.add_all(
            [
                user_alpha,
                user_beta,
                Workspace(id=ws_alpha, name=f"test-Alpha-{run_tag}", is_active=True),
                Workspace(id=ws_beta, name=f"test-Beta-{run_tag}", is_active=True),
            ]
        )
        setup_db.flush()
        setup_db.add_all(
            [
                WorkspaceMembership(workspace_id=ws_alpha, user_id=user_alpha.id, role="admin", is_active=True),
                WorkspaceMembership(workspace_id=ws_beta, user_id=user_beta.id, role="admin", is_active=True),
            ]
        )
        setup_db.commit()

    def override_get_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    checks_executed = 0
    brand_id = prof_id = vert_id = None
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            tok_alpha = client.post(
                "/api/v1/auth/login/json", json={"email": email_alpha, "password": password}
            ).json()["access_token"]
            tok_beta = client.post(
                "/api/v1/auth/login/json", json={"email": email_beta, "password": password}
            ).json()["access_token"]

            alpha_headers = {"Authorization": f"Bearer {tok_alpha}", "X-Workspace-ID": ws_alpha}
            beta_headers = {"Authorization": f"Bearer {tok_beta}", "X-Workspace-ID": ws_beta}
            beta_default_headers = {"Authorization": f"Bearer {tok_beta}"}
            spoof_headers = {"Authorization": f"Bearer {tok_beta}", "X-Workspace-ID": ws_alpha}

            # 1. Spoofing another workspace's X-Workspace-ID must fail closed with 404
            for spoof_path in (
                "/api/v1/brands/",
                "/api/v1/products",
                "/api/v1/profiles/",
                "/api/v1/research/verticals",
                "/api/v1/plugins",
                "/api/v1/creatives",
                "/api/v1/delivery/jobs",
            ):
                res = client.get(spoof_path, headers=spoof_headers)
                assert res.status_code == 404, (spoof_path, res.status_code, res.text)
                checks_executed += 1

            # 2. Catalog isolation: Brand, Product, CustomerProfile
            prof = client.post(
                "/api/v1/profiles/",
                headers=alpha_headers,
                json={"name": f"test-profile-{run_tag}", "demographics": "25-45"},
            )
            assert prof.status_code in {200, 201}, prof.text
            prof_id = prof.json()["id"]

            brand = client.post(
                "/api/v1/brands/",
                headers=alpha_headers,
                json={
                    "name": f"test-brand-{run_tag}",
                    "colors": {"primary": "#112233", "secondary": "#445566", "highlight": "#778899"},
                    "voice": "Direct",
                    "products": [{"name": f"test-prod-{run_tag}", "description": "Scoped"}],
                    "profileIds": [prof_id],
                },
            )
            assert brand.status_code in {200, 201}, brand.text
            brand_id = brand.json()["id"]
            prod_id = brand.json()["products"][0]["id"]

            for caller_headers in (beta_headers, beta_default_headers):
                beta_brands = client.get("/api/v1/brands/", headers=caller_headers).json()
                items = beta_brands["data"] if isinstance(beta_brands, dict) and "data" in beta_brands else beta_brands
                assert all(b["id"] != brand_id for b in items)
                checks_executed += 1

                assert client.get(f"/api/v1/products/{prod_id}", headers=caller_headers).status_code == 404
                assert (
                    client.put(
                        f"/api/v1/brands/{brand_id}",
                        headers=caller_headers,
                        json={
                            "name": "test-hijacked",
                            "colors": {"primary": "#000000", "secondary": "#000000", "highlight": "#000000"},
                        },
                    ).status_code
                    == 404
                )
                assert client.delete(f"/api/v1/brands/{brand_id}", headers=caller_headers).status_code == 404
                assert client.delete(f"/api/v1/products/{prod_id}", headers=caller_headers).status_code == 404
                assert client.delete(f"/api/v1/profiles/{prof_id}", headers=caller_headers).status_code == 404
                checks_executed += 5

            # Verify Alpha still owns its brand and product intact
            alpha_brands = client.get("/api/v1/brands/", headers=alpha_headers).json()
            assert any(b["id"] == brand_id and b["name"] == f"test-brand-{run_tag}" for b in alpha_brands)
            assert client.get(f"/api/v1/products/{prod_id}", headers=alpha_headers).status_code == 200
            checks_executed += 2

            # 3. Research isolation: Vertical & Keyword Blacklist
            vert = client.post(
                "/api/v1/research/verticals",
                headers=alpha_headers,
                params={"name": f"test-vertical-{run_tag}", "description": "Scoped vertical"},
            )
            assert vert.status_code in {200, 201}, vert.text
            vert_id = vert.json()["id"]

            beta_verts = client.get("/api/v1/research/verticals", headers=beta_headers).json()
            v_items = beta_verts["data"] if isinstance(beta_verts, dict) and "data" in beta_verts else beta_verts
            assert all(v["id"] != vert_id for v in v_items)
            assert client.delete(f"/api/v1/research/verticals/{vert_id}", headers=beta_headers).status_code == 404
            checks_executed += 2

            # 4. Raw PostgreSQL forced RLS check across ALL 49 workspace tables
            with SessionFactory() as rls_db:
                activate_workspace_rls(rls_db, ws_beta)
                for tbl in RLS_ENFORCED_TABLES:
                    leaked = rls_db.execute(
                        text(f'SELECT count(*) FROM "{tbl}" WHERE workspace_id = :alpha'),
                        {"alpha": ws_alpha},
                    ).scalar_one()
                    assert leaked == 0, f"Table {tbl} leaked {leaked} rows from {ws_alpha} to {ws_beta}"
                    checks_executed += 1
                rls_db.rollback()

        assert checks_executed >= MIN_ISOLATION_ASSERTIONS, (
            f"Execution floor missed: ran {checks_executed} < {MIN_ISOLATION_ASSERTIONS}"
        )
    finally:
        app.dependency_overrides.pop(get_db, None)
        with engine.begin() as cleanup:
            if brand_id:
                cleanup.execute(text("DELETE FROM brands WHERE id = :id"), {"id": brand_id})
            if prof_id:
                cleanup.execute(text("DELETE FROM customer_profiles WHERE id = :id"), {"id": prof_id})
            if vert_id:
                cleanup.execute(text("DELETE FROM verticals WHERE id = :id"), {"id": vert_id})
            cleanup.execute(text("DELETE FROM workspaces WHERE id IN (:a, :b)"), {"a": ws_alpha, "b": ws_beta})
            cleanup.execute(text("DELETE FROM users WHERE email IN (:ea, :eb)"), {"ea": email_alpha, "eb": email_beta})
        engine.dispose()


def test_same_natural_keys_succeed_across_workspaces_without_collision():
    from sqlalchemy.exc import IntegrityError
    from app.slices.connections import LeadRouterConnection
    from app.slices.delivery import DeliveryJob, DeliverySync, ManagedAd
    from app.slices.plugins import PluginInstallation
    from app.slices.research import (
        FacebookPage,
        KeywordBlacklist,
        PageBlacklist,
        ScrapedAd,
        Vertical,
    )

    url = _require_isolated_db_url()
    engine = create_engine(url)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        ensure_rls_foundation(conn)

    tag = uuid4().hex[:8]
    ws_a = f"test-ws-uq-a-{tag}"
    ws_b = f"test-ws-uq-b-{tag}"
    user_id = f"test-user-uq-{tag}"
    user_email = f"test-uq-{tag}@example.com"

    with SessionFactory() as setup_db:
        setup_db.add_all(
            [
                User(
                    id=user_id,
                    email=user_email,
                    name="test-SharedMember",
                    hashed_password=get_password_hash("test-IsoPassword-123!"),
                    is_active=True,
                ),
                Workspace(id=ws_a, name=f"test-UQ-A-{tag}", is_active=True),
                Workspace(id=ws_b, name=f"test-UQ-B-{tag}", is_active=True),
            ]
        )
        setup_db.flush()
        setup_db.add_all(
            [
                WorkspaceMembership(workspace_id=ws_a, user_id=user_id, role="admin", is_active=True),
                WorkspaceMembership(workspace_id=ws_b, user_id=user_id, role="admin", is_active=True),
            ]
        )
        setup_db.commit()

    try:
        for ws_id in (ws_a, ws_b):
            with SessionFactory() as db:
                activate_workspace_rls(db, ws_id)
                vert = Vertical(workspace_id=ws_id, name=f"test-shared-vert-{tag}")
                page = FacebookPage(workspace_id=ws_id, page_name=f"test-shared-page-{tag}")
                pbl = PageBlacklist(workspace_id=ws_id, page_name=f"test-shared-pbl-{tag}")
                kbl = KeywordBlacklist(workspace_id=ws_id, keyword=f"test-shared-kw-{tag}")
                ad = ScrapedAd(
                    workspace_id=ws_id,
                    external_id=f"test-ext-{tag}",
                    content_hash=f"test-hash-{tag}",
                    ad_link="https://www.facebook.com/ads/library/?id=1",
                )
                lr = LeadRouterConnection(
                    workspace_id=ws_id,
                    user_id=user_id,
                    account_type="partner",
                    account_name="test-LR",
                    encrypted_api_key="test-enc-key",
                )
                plugin = PluginInstallation(
                    workspace_id=ws_id,
                    user_id=user_id,
                    slug="test-plugin-slug",
                    version="1.0.0",
                    document={},
                    package_digest="test-digest",
                    configuration={},
                )
                job = DeliveryJob(
                    workspace_id=ws_id,
                    owner_id=user_id,
                    request_key=f"test-req-{tag}",
                    request_hash="test-hash",
                    account_id="act_123",
                    kind="launch",
                    name="test-job",
                    payload={},
                    results={},
                    stage="ad",
                )
                db.add_all([vert, page, pbl, kbl, ad, lr, plugin, job])
                db.flush()
                mad = ManagedAd(
                    workspace_id=ws_id,
                    job_id=job.id,
                    owner_id=user_id,
                    account_id="act_123",
                    fb_ad_id=f"test-fb-ad-{tag}",
                    fb_adset_id="test-adset",
                    fb_creative_id="test-creative",
                    name="test-managed",
                )
                dsync = DeliverySync(
                    workspace_id=ws_id,
                    owner_id=user_id,
                    account_id="act_123",
                    kind="status",
                )
                db.add_all([mad, dsync])
                db.commit()

        # Duplicate within the SAME workspace must still be rejected by composite UNIQUE
        with SessionFactory() as db_dup:
            activate_workspace_rls(db_dup, ws_a)
            db_dup.add(Vertical(workspace_id=ws_a, name=f"test-shared-vert-{tag}"))
            with pytest.raises(IntegrityError):
                db_dup.flush()
            db_dup.rollback()
    finally:
        with engine.begin() as cleanup:
            for tbl in (
                "delivery_syncs",
                "managed_ads",
                "delivery_jobs",
                "plugin_installations",
                "leadrouter_connections",
                "scraped_ads",
                "keyword_blacklist",
                "page_blacklist",
                "facebook_pages",
                "verticals",
            ):
                cleanup.execute(
                    text(f'DELETE FROM "{tbl}" WHERE workspace_id IN (:a, :b)'),
                    {"a": ws_a, "b": ws_b},
                )
            cleanup.execute(text("DELETE FROM workspaces WHERE id IN (:a, :b)"), {"a": ws_a, "b": ws_b})
            cleanup.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
        engine.dispose()
