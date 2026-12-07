"""Real-Postgres RLS and HTTP isolation tests for the creative_studio slice."""

from __future__ import annotations

import io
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
from app.slices.creative_studio import (
    AdStyle,
    CreativeAsset,
    CreativeEvent,
    GeneratedAd,
    Prompt,
    WinningAd,
    ad_styles_router,
    creatives_router,
    generated_ads_router,
    prompts_router,
    register_generated_asset,
    templates_router,
)
from app.slices.rls import activate_workspace_rls, audit_database_rls, ensure_rls_foundation

PNG_BYTES = b"\x89PNG\r\n\x1a\ntest-creative-image"


def _require_isolated_engine():
    db_url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(db_url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path.startswith("/test_")
    return create_engine(db_url, pool_size=2, max_overflow=2)


@pytest.fixture
def creative_rls_env(monkeypatch):
    engine = _require_isolated_engine()
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)
        findings = audit_database_rls(
            conn,
            ("winning_ads", "generated_ads", "prompts", "ad_styles", "creative_assets", "creative_events"),
        )
        assert findings == [], findings

    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    suffix = uuid4().hex[:8]
    ws_alpha = f"test-ws-alpha-{suffix}"
    ws_beta = f"test-ws-beta-{suffix}"
    ws_outsider = f"test-ws-outsider-{suffix}"
    email = f"test-creative-{suffix}@example.com"

    with session_factory() as db:
        perms = []
        for perm_name in ("ads:write", "ads:delete", "campaigns:write", "templates:write"):
            perm = db.query(Permission).filter(Permission.name == perm_name).first()
            if not perm:
                perm = Permission(name=perm_name, description=perm_name)
                db.add(perm)
            perms.append(perm)
        db.flush()

        role = db.query(Role).filter(Role.name == "admin").first()
        if not role:
            role = Role(name="admin", description="Admin")
            db.add(role)
            db.flush()
        for perm in perms:
            if perm not in role.permissions:
                role.permissions.append(perm)

        user = User(
            id=f"test-user-{suffix}",
            email=email,
            hashed_password=get_password_hash("test-password-123"),
            name="test-creative-operator",
            is_active=True,
            roles=[role],
        )
        db.add(user)
        for ws_id in (ws_alpha, ws_beta, ws_outsider):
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
    monkeypatch.setattr(
        "app.creatives.api.store_upload",
        lambda _file: f"https://media.example.com/test-{suffix}.png",
    )
    monkeypatch.setattr(
        "app.creatives.api.analyze_media",
        lambda *_args: {"background": "studio", "lighting": "soft", "color_scheme": "warm"},
    )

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
            "ws_outsider": ws_outsider,
            "alpha_headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws_alpha},
            "beta_headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws_beta},
            "outsider_headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws_outsider},
            "suffix": suffix,
        }

    app.dependency_overrides.pop(get_db, None)
    with engine.begin() as conn:
        for table in (
            "creative_events",
            "creative_assets",
            "generated_ads",
            "winning_ads",
            "prompts",
            "ad_styles",
        ):
            conn.execute(
                text(f'DELETE FROM "{table}" WHERE workspace_id IN (:a, :b, :c)'),
                {"a": ws_alpha, "b": ws_beta, "c": ws_outsider},
            )
        conn.execute(text("DELETE FROM workspace_memberships WHERE workspace_id IN (:a, :b, :c)"), {"a": ws_alpha, "b": ws_beta, "c": ws_outsider})
        conn.execute(text("DELETE FROM workspaces WHERE id IN (:a, :b, :c)"), {"a": ws_alpha, "b": ws_beta, "c": ws_outsider})
        conn.execute(text("DELETE FROM refresh_tokens WHERE user_id = :uid"), {"uid": user_id})
        conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
    engine.dispose()


def test_creative_studio_front_door_exports_routers():
    assert templates_router is not None
    assert prompts_router is not None
    assert ad_styles_router is not None
    assert generated_ads_router is not None
    assert creatives_router is not None
    assert callable(register_generated_asset)


def test_creative_studio_http_and_postgres_rls_isolate_workspaces(creative_rls_env):
    client = creative_rls_env["client"]
    alpha_headers = creative_rls_env["alpha_headers"]
    beta_headers = creative_rls_env["beta_headers"]
    outsider_headers = creative_rls_env["outsider_headers"]
    ws_alpha = creative_rls_env["ws_alpha"]
    ws_beta = creative_rls_env["ws_beta"]
    suffix = creative_rls_env["suffix"]
    session_factory = creative_rls_env["session_factory"]

    template_id = f"test-tpl-{suffix}"
    prompt_id = f"test-prompt-{suffix}"
    style_id = f"test-style-{suffix}"
    gen_ad_id = f"test-gen-ad-{suffix}"

    with session_factory() as db:
        activate_workspace_rls(db, ws_alpha)
        db.add(
            WinningAd(
                id=template_id,
                workspace_id=ws_alpha,
                name="test-alpha-template",
                image_url="https://media.example.com/test-tpl.png",
                template_category="Retail",
                design_style="Minimal",
            )
        )
        db.commit()

    prompt_resp = client.post(
        "/api/v1/prompts/",
        headers=alpha_headers,
        json={
            "id": prompt_id,
            "name": "test-alpha-prompt",
            "category": "copy",
            "template": "Write copy for {product}",
            "variables": ["product"],
        },
    )
    assert prompt_resp.status_code == 200, prompt_resp.text

    style_resp = client.post(
        "/api/v1/ad-styles/",
        headers=alpha_headers,
        json={
            "id": style_id,
            "name": "test-alpha-style",
            "category": "studio",
            "mood": "Clean",
        },
    )
    assert style_resp.status_code == 200, style_resp.text

    batch_resp = client.post(
        "/api/v1/generated-ads/batch",
        headers=alpha_headers,
        json={
            "ads": [
                {
                    "id": gen_ad_id,
                    "templateId": template_id,
                    "imageUrl": "https://media.example.com/test-ad.png",
                    "headline": "test-alpha-headline",
                    "body": "test-alpha-body",
                    "cta": "LEARN_MORE",
                }
            ]
        },
    )
    assert batch_resp.status_code == 200, batch_resp.text
    assert batch_resp.json()["count"] == 1

    upload_resp = client.post(
        "/api/v1/creatives/uploads",
        headers=alpha_headers,
        files={"file": ("test.png", io.BytesIO(PNG_BYTES), "image/png")},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    asset_id = upload_resp.json()["id"]

    analyze_resp = client.post(f"/api/v1/creatives/{asset_id}/analyze", headers=alpha_headers)
    assert analyze_resp.status_code == 200, analyze_resp.text

    # Alpha sees its records
    assert any(row["id"] == template_id for row in client.get("/api/v1/templates/", headers=alpha_headers).json())
    assert any(row["id"] == prompt_id for row in client.get("/api/v1/prompts/", headers=alpha_headers).json())
    assert any(row["id"] == style_id for row in client.get("/api/v1/ad-styles/", headers=alpha_headers).json())
    assert any(row["id"] == gen_ad_id for row in client.get("/api/v1/generated-ads/", headers=alpha_headers).json())
    assert client.get("/api/v1/creatives", headers=alpha_headers).json()["pagination"]["total"] == 2

    # Non-member workspace fails closed with 404
    assert client.get("/api/v1/creatives", headers=outsider_headers).status_code == 404

    # Beta cannot read or mutate Alpha's records via HTTP API
    assert client.get("/api/v1/templates/", headers=beta_headers).json() == []
    assert client.get(f"/api/v1/templates/{template_id}/preview", headers=beta_headers).status_code == 404
    assert client.get("/api/v1/prompts/", headers=beta_headers).json() == []
    assert client.put(f"/api/v1/prompts/{prompt_id}", headers=beta_headers, json={"name": "hijack"}).status_code == 404
    assert client.delete(f"/api/v1/prompts/{prompt_id}", headers=beta_headers).status_code == 404
    assert client.get("/api/v1/ad-styles/", headers=beta_headers).json() == []
    assert client.delete(f"/api/v1/ad-styles/{style_id}", headers=beta_headers).status_code == 404
    assert client.get("/api/v1/generated-ads/", headers=beta_headers).json() == []
    assert client.delete(f"/api/v1/generated-ads/{gen_ad_id}", headers=beta_headers).status_code == 404
    assert client.get("/api/v1/creatives", headers=beta_headers).json()["data"] == []
    assert client.get(f"/api/v1/creatives/{asset_id}", headers=beta_headers).status_code == 404
    assert (
        client.patch(
            f"/api/v1/creatives/{asset_id}",
            headers=beta_headers,
            json={"expected_revision": 1, "metadata": analyze_resp.json()["metadata"]},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/creatives/{asset_id}", headers=beta_headers).status_code == 404

    # Raw SQL under PostgreSQL RLS in Workspace Beta sees 0 rows and cannot mutate or forge Alpha rows
    with session_factory() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        for tbl in ("winning_ads", "prompts", "ad_styles", "generated_ads", "creative_assets", "creative_events"):
            rows = db_beta.execute(text(f'SELECT id FROM "{tbl}"')).fetchall()
            assert rows == [], f"Expected 0 rows in {tbl} for beta, got {rows}"

        upd = db_beta.execute(
            text("UPDATE creative_assets SET name = 'hijacked' WHERE id = :aid"),
            {"aid": asset_id},
        )
        assert upd.rowcount == 0
        dele = db_beta.execute(
            text("DELETE FROM generated_ads WHERE id = :gid"),
            {"gid": gen_ad_id},
        )
        assert dele.rowcount == 0

        with pytest.raises(DBAPIError):
            db_beta.execute(
                text(
                    "INSERT INTO prompts (id, workspace_id, name, category, template) "
                    "VALUES (:pid, :ws, 'spoof', 'copy', 'spoof')"
                ),
                {"pid": f"test-spoof-{suffix}", "ws": ws_alpha},
            )
        db_beta.rollback()
