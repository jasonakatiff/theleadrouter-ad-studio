"""Real PostgreSQL Row-Level Security isolation tests for the catalog slice."""

from __future__ import annotations

import os
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

from app.core.security import create_access_token, get_password_hash
from app.database import Base, get_db
from app.main import app
from app.slices.catalog import (
    Brand,
    CustomerProfile,
    Product,
    brand_profiles,
    get_brand_snapshot,
    get_product_snapshot,
)
from app.slices.platform import (
    Permission,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)
from app.slices.rls import activate_workspace_rls, ensure_rls_foundation

ALPHA_WS = "test-ws-alpha"
BETA_WS = "test-ws-beta"
OUTSIDER_WS = "test-ws-outsider"


def _isolated_engine():
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path.startswith(
        "/test_"
    ), "Catalog RLS tests require an isolated localhost test_* PostgreSQL database"
    return create_engine(url, pool_size=1, max_overflow=0)


@pytest.fixture
def catalog_rls_env():
    engine = _isolated_engine()
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        ensure_rls_foundation(conn)

    member_id = f"test-user-member-{uuid4()}"
    outsider_id = f"test-user-outsider-{uuid4()}"

    with SessionFactory() as seed_db:
        perm_names = [
            "brands:write",
            "brands:delete",
            "products:write",
            "products:delete",
            "profiles:write",
            "profiles:delete",
        ]
        perms: list[Permission] = []
        for pname in perm_names:
            perm = seed_db.query(Permission).filter(Permission.name == pname).first()
            if perm is None:
                perm = Permission(name=pname, description=f"Test {pname}")
                seed_db.add(perm)
            perms.append(perm)
        seed_db.flush()

        role = seed_db.query(Role).filter(Role.name == "test-catalog-admin").first()
        if role is None:
            role = Role(name="test-catalog-admin", description="Test catalog role")
            seed_db.add(role)
            seed_db.flush()
        for perm in perms:
            if perm not in role.permissions:
                role.permissions.append(perm)

        for ws_id, ws_name in (
            (ALPHA_WS, "test-Workspace Alpha"),
            (BETA_WS, "test-Workspace Beta"),
            (OUTSIDER_WS, "test-Workspace Outsider"),
        ):
            if seed_db.get(Workspace, ws_id) is None:
                seed_db.add(Workspace(id=ws_id, name=ws_name, is_active=True))

        member_user = User(
            id=member_id,
            email=f"{member_id}@example.com",
            hashed_password=get_password_hash("test-password"),
            name="test-Catalog Member",
            is_active=True,
        )
        member_user.roles.append(role)

        outsider_user = User(
            id=outsider_id,
            email=f"{outsider_id}@example.com",
            hashed_password=get_password_hash("test-password"),
            name="test-Catalog Outsider",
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
                cleanup_db.execute(
                    delete(brand_profiles).where(brand_profiles.c.workspace_id == ws_id)
                )
                cleanup_db.query(Product).filter(Product.workspace_id == ws_id).delete()
                cleanup_db.query(Brand).filter(Brand.workspace_id == ws_id).delete()
                cleanup_db.query(CustomerProfile).filter(
                    CustomerProfile.workspace_id == ws_id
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


def test_catalog_workspace_rls_isolates_brands_products_and_profiles(catalog_rls_env):
    client: TestClient = catalog_rls_env["client"]
    alpha_headers = catalog_rls_env["alpha_headers"]
    beta_headers = catalog_rls_env["beta_headers"]
    session_factory = catalog_rls_env["session_factory"]

    profile_res = client.post(
        "/api/v1/profiles",
        headers=alpha_headers,
        json={
            "name": "test-Alpha Buyer Persona",
            "demographics": "Adults 30-50",
            "painPoints": "Slow lead follow-up",
            "goals": "Automated qualification",
        },
    )
    assert profile_res.status_code == 200, profile_res.text
    alpha_profile_id = profile_res.json()["id"]

    brand_res = client.post(
        "/api/v1/brands",
        headers=alpha_headers,
        json={
            "name": "test-Alpha Brand",
            "logo": "https://example.com/alpha-logo.png",
            "voice": "Direct and concise",
            "colors": {
                "primary": "#112233",
                "secondary": "#445566",
                "highlight": "#778899",
            },
            "products": [
                {
                    "name": "test-Alpha Embedded Product",
                    "description": "Created inside Alpha brand",
                    "product_shots": ["https://example.com/shot-a.png"],
                }
            ],
            "profileIds": [alpha_profile_id],
        },
    )
    assert brand_res.status_code == 200, brand_res.text
    alpha_brand = brand_res.json()
    alpha_brand_id = alpha_brand["id"]
    assert alpha_brand["profileIds"] == [alpha_profile_id]
    assert len(alpha_brand["products"]) == 1

    standalone_prod_res = client.post(
        "/api/v1/products/",
        headers=alpha_headers,
        json={
            "name": "test-Alpha Standalone Product",
            "description": "Added via products endpoint",
            "brand_id": alpha_brand_id,
            "product_shots": ["https://example.com/shot-b.png"],
            "default_url": "https://example.com/alpha",
        },
    )
    assert standalone_prod_res.status_code == 200, standalone_prod_res.text
    alpha_product_id = standalone_prod_res.json()["id"]

    # Alpha reads its own records
    assert len(client.get("/api/v1/brands", headers=alpha_headers).json()) == 1
    assert len(client.get("/api/v1/products", headers=alpha_headers).json()) == 2
    assert len(client.get("/api/v1/profiles", headers=alpha_headers).json()) == 1
    assert (
        client.get(
            f"/api/v1/products/{alpha_product_id}", headers=alpha_headers
        ).status_code
        == 200
    )

    # Beta sees empty lists and 404s on every Alpha entity
    assert client.get("/api/v1/brands", headers=beta_headers).json() == []
    assert client.get("/api/v1/products", headers=beta_headers).json() == []
    assert client.get("/api/v1/profiles", headers=beta_headers).json() == []

    assert (
        client.get(
            f"/api/v1/products/{alpha_product_id}", headers=beta_headers
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/brands/{alpha_brand_id}",
            headers=beta_headers,
            json={
                "name": "test-Beta Hijack",
                "colors": {
                    "primary": "#000000",
                    "secondary": "#111111",
                    "highlight": "#222222",
                },
                "products": [],
                "profileIds": [],
            },
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/brands/{alpha_brand_id}", headers=beta_headers
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/products/{alpha_product_id}",
            headers=beta_headers,
            json={"name": "test-Beta Hijack Product"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/products/{alpha_product_id}", headers=beta_headers
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/products/",
            headers=beta_headers,
            json={"name": "test-Cross Workspace FK", "brand_id": alpha_brand_id},
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/profiles/{alpha_profile_id}",
            headers=beta_headers,
            json={"name": "test-Beta Hijack Profile"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/profiles/{alpha_profile_id}", headers=beta_headers
        ).status_code
        == 404
    )

    # Updating Alpha brand profileIds under non-default workspace succeeds with RLS
    second_profile_res = client.post(
        "/api/v1/profiles",
        headers=alpha_headers,
        json={"name": "test-Alpha Second Persona"},
    )
    second_profile_id = second_profile_res.json()["id"]
    update_res = client.put(
        f"/api/v1/brands/{alpha_brand_id}",
        headers=alpha_headers,
        json={
            "name": "test-Alpha Brand Updated",
            "colors": {
                "primary": "#112233",
                "secondary": "#445566",
                "highlight": "#778899",
            },
            "products": [
                {
                    "id": alpha_product_id,
                    "name": "test-Alpha Standalone Product",
                    "description": "Kept on update",
                }
            ],
            "profileIds": [alpha_profile_id, second_profile_id],
        },
    )
    assert update_res.status_code == 200, update_res.text
    assert set(update_res.json()["profileIds"]) == {
        alpha_profile_id,
        second_profile_id,
    }

    # Verify cross-slice DTO snapshot helpers respect workspace + RLS
    with session_factory() as alpha_db:
        activate_workspace_rls(alpha_db, ALPHA_WS)
        brand_snap = get_brand_snapshot(alpha_db, ALPHA_WS, alpha_brand_id)
        prod_snap = get_product_snapshot(alpha_db, ALPHA_WS, alpha_product_id)
        assert brand_snap is not None
        assert brand_snap["name"] == "test-Alpha Brand Updated"
        assert prod_snap is not None
        assert prod_snap["brand_id"] == alpha_brand_id

    with session_factory() as beta_db:
        activate_workspace_rls(beta_db, BETA_WS)
        assert get_brand_snapshot(beta_db, BETA_WS, alpha_brand_id) is None
        assert get_product_snapshot(beta_db, BETA_WS, alpha_product_id) is None


def test_catalog_non_member_workspace_returns_404(catalog_rls_env):
    client: TestClient = catalog_rls_env["client"]
    unjoined_headers = catalog_rls_env["unjoined_headers"]
    outsider_alpha_headers = catalog_rls_env["outsider_alpha_headers"]

    for headers in (unjoined_headers, outsider_alpha_headers):
        assert client.get("/api/v1/brands", headers=headers).status_code == 404
        assert client.get("/api/v1/products", headers=headers).status_code == 404
        assert client.get("/api/v1/profiles", headers=headers).status_code == 404
        assert (
            client.post(
                "/api/v1/brands",
                headers=headers,
                json={
                    "name": "test-Denied Brand",
                    "colors": {
                        "primary": "#111111",
                        "secondary": "#222222",
                        "highlight": "#333333",
                    },
                    "products": [],
                    "profileIds": [],
                },
            ).status_code
            == 404
        )
