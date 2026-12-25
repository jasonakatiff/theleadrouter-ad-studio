"""Real PostgreSQL 15 Row-Level Security and state machine tests for plugins."""

from __future__ import annotations

import os
from types import SimpleNamespace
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
from app.core.security import create_access_token, get_password_hash
from app.database import Base, get_db
from app.main import app
from app.slices.platform import User, Workspace, WorkspaceMembership
from app.slices.plugins import (
    InvalidPluginRunTransitionError,
    PLUGIN_RUN_TRANSITIONS,
    PluginInstallation,
    PluginRun,
    assert_plugin_run_transition,
    can_transition_plugin_run,
    transition_plugin_run,
)
from app.slices.rls import activate_workspace_rls, audit_database_rls, ensure_rls_foundation

limiter.enabled = False

PLUGINS_RLS_TABLES = ("plugin_installations", "plugin_runs")


def _sample_package(slug: str, execution: str = "service") -> dict:
    return {
        "schemaVersion": 1,
        "slug": slug,
        "name": f"test-{slug}",
        "version": "1.0.0",
        "description": "test-Isolated workspace plugin package.",
        "category": "prompts",
        "execution": execution,
        "inputs": [{"name": "product", "label": "Product", "required": True}],
        "configFields": [{"name": "voice", "label": "Voice", "default": "Direct"}],
        "template": {"brief": "{{voice}}: {{product}}"} if execution == "template" else None,
    }


def _require_isolated_postgres_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        raise RuntimeError("Plugins RLS tests require an isolated localhost test_* PostgreSQL database")
    return url


@pytest.fixture
def plugins_rls_env():
    url = _require_isolated_postgres_url()
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)
        assert audit_database_rls(conn, PLUGINS_RLS_TABLES) == []

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    suffix = uuid4().hex[:8]
    ws_alpha_id = f"test-ws-alpha-{suffix}"
    ws_beta_id = f"test-ws-beta-{suffix}"

    with session_factory() as db:
        ws_alpha = Workspace(id=ws_alpha_id, name="test-Plugins Alpha", is_active=True)
        ws_beta = Workspace(id=ws_beta_id, name="test-Plugins Beta", is_active=True)
        user_alpha = User(
            email=f"test-plug-alpha-{suffix}@example.com",
            hashed_password=get_password_hash("test-pass"),
            name="test-Alpha Plugin User",
            is_active=True,
        )
        user_beta = User(
            email=f"test-plug-beta-{suffix}@example.com",
            hashed_password=get_password_hash("test-pass"),
            name="test-Beta Plugin User",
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
        db.commit()
        user_alpha_id = user_alpha.id
        user_beta_id = user_beta.id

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
                "suffix": suffix,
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
                text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                {"ua": user_alpha_id, "ub": user_beta_id},
            )
            cleanup_db.execute(
                text("DELETE FROM workspaces WHERE id IN (:wa, :wb)"),
                {"wa": ws_alpha_id, "wb": ws_beta_id},
            )
            cleanup_db.commit()
        engine.dispose()


def test_plugin_run_state_machine_enforces_legal_transitions():
    assert set(PLUGIN_RUN_TRANSITIONS["queued"]) == {"running", "cancelled", "expired"}
    assert set(PLUGIN_RUN_TRANSITIONS["running"]) == {"succeeded", "failed", "cancelled", "expired"}
    for terminal in ("succeeded", "failed", "cancelled", "expired"):
        assert PLUGIN_RUN_TRANSITIONS[terminal] == frozenset()

    assert can_transition_plugin_run("queued", "running") is True
    assert can_transition_plugin_run("queued", "succeeded") is False
    assert can_transition_plugin_run("running", "succeeded") is True
    assert can_transition_plugin_run("running", "failed") is True
    assert can_transition_plugin_run("succeeded", "running") is False

    dummy_run = SimpleNamespace(status="queued")
    assert transition_plugin_run(dummy_run, "running") == "running"
    assert dummy_run.status == "running"
    assert transition_plugin_run(dummy_run, "succeeded") == "succeeded"
    assert dummy_run.status == "succeeded"

    with pytest.raises(InvalidPluginRunTransitionError):
        assert_plugin_run_transition("queued", "succeeded")
    with pytest.raises(InvalidPluginRunTransitionError):
        transition_plugin_run(dummy_run, "cancelled")


def test_plugin_installations_runs_and_workers_enforce_workspace_rls(plugins_rls_env):
    client = plugins_rls_env["client"]
    ws_alpha = plugins_rls_env["ws_alpha"]
    ws_beta = plugins_rls_env["ws_beta"]
    suffix = plugins_rls_env["suffix"]

    # Non-member request to Workspace Alpha returns 404
    assert (
        client.get("/api/v1/plugins", headers=plugins_rls_env["beta_headers_ws_alpha"]).status_code
        == 404
    )

    # Install a service plugin in Workspace Alpha, mint a worker key, and enqueue a run
    install_res = client.post(
        "/api/v1/plugins",
        headers=plugins_rls_env["alpha_headers_ws_alpha"],
        json=_sample_package(f"test-alpha-svc-{suffix}", execution="service"),
    )
    assert install_res.status_code == 201, install_res.text
    alpha_plugin = install_res.json()["data"]
    alpha_plugin_id = alpha_plugin["id"]

    key_res = client.post(
        f"/api/v1/plugins/{alpha_plugin_id}/worker-key",
        headers=plugins_rls_env["alpha_headers_ws_alpha"],
        json={"expiresInDays": 30},
    )
    assert key_res.status_code == 201, key_res.text
    alpha_worker_headers = {"Authorization": f"Bearer {key_res.json()['workerKey']}"}

    run_res = client.post(
        f"/api/v1/plugins/{alpha_plugin_id}/runs",
        headers=plugins_rls_env["alpha_headers_ws_alpha"],
        json={"requestId": str(uuid4()), "inputs": {"product": "test-Espresso"}},
    )
    assert run_res.status_code == 202, run_res.text
    alpha_run_id = run_res.json()["data"]["id"]

    # Workspace Beta (both User Beta and User Alpha scoped to Beta) cannot list, read, run, or mutate Alpha's plugin/run
    for headers in (
        plugins_rls_env["beta_headers_ws_beta"],
        plugins_rls_env["alpha_headers_ws_beta"],
    ):
        assert client.get("/api/v1/plugins", headers=headers).json()["data"] == []
        assert client.get("/api/v1/plugins/runs", headers=headers).json()["data"] == []
        assert client.get(f"/api/v1/plugins/{alpha_plugin_id}", headers=headers).status_code == 404
        assert (
            client.get(f"/api/v1/plugins/{alpha_plugin_id}/package", headers=headers).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/plugins/{alpha_plugin_id}",
                headers=headers,
                json={"enabled": False},
            ).status_code
            == 404
        )
        assert (
            client.delete(f"/api/v1/plugins/{alpha_plugin_id}", headers=headers).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/plugins/{alpha_plugin_id}/runs",
                headers=headers,
                json={"requestId": str(uuid4()), "inputs": {"product": "test-Tea"}},
            ).status_code
            == 404
        )
        assert client.get(f"/api/v1/plugins/runs/{alpha_run_id}", headers=headers).status_code == 404
        assert (
            client.post(
                f"/api/v1/plugins/runs/{alpha_run_id}/cancel",
                headers=headers,
            ).status_code
            == 404
        )

    # Install a service plugin in Workspace Beta and prove Beta's worker cannot see or claim Alpha's job
    beta_install = client.post(
        "/api/v1/plugins",
        headers=plugins_rls_env["beta_headers_ws_beta"],
        json=_sample_package(f"test-beta-svc-{suffix}", execution="service"),
    )
    assert beta_install.status_code == 201, beta_install.text
    beta_plugin_id = beta_install.json()["data"]["id"]
    beta_key = client.post(
        f"/api/v1/plugins/{beta_plugin_id}/worker-key",
        headers=plugins_rls_env["beta_headers_ws_beta"],
        json={"expiresInDays": 30},
    ).json()["workerKey"]
    beta_worker_headers = {"Authorization": f"Bearer {beta_key}"}

    assert client.get("/api/v1/plugin-worker/jobs", headers=beta_worker_headers).json()["data"] == []
    assert (
        client.post(
            f"/api/v1/plugin-worker/jobs/{alpha_run_id}/claim",
            headers=beta_worker_headers,
        ).status_code
        == 404
    )

    # Alpha's worker claims and completes Alpha's queued run through legal state transitions
    jobs_list = client.get("/api/v1/plugin-worker/jobs", headers=alpha_worker_headers).json()["data"]
    assert [j["id"] for j in jobs_list] == [alpha_run_id]
    claim = client.post(
        f"/api/v1/plugin-worker/jobs/{alpha_run_id}/claim",
        headers=alpha_worker_headers,
    )
    assert claim.status_code == 200, claim.text
    lease_token = claim.json()["leaseToken"]
    assert claim.json()["data"]["status"] == "running"

    done = client.post(
        f"/api/v1/plugin-worker/jobs/{alpha_run_id}/result",
        headers=alpha_worker_headers,
        json={"leaseToken": lease_token, "output": {"brief": "test-Alpha Done"}},
    )
    assert done.status_code == 200, done.text
    assert done.json()["data"]["status"] == "succeeded"

    # Verify PostgreSQL forced RLS directly in Workspace Beta session
    with plugins_rls_env["session_factory"]() as db_beta:
        activate_workspace_rls(db_beta, ws_beta)
        visible_ids = {row.id for row in db_beta.query(PluginInstallation).all()}
        assert alpha_plugin_id not in visible_ids
        assert beta_plugin_id in visible_ids
        assert db_beta.query(PluginRun).all() == []

        upd = db_beta.execute(
            text("UPDATE plugin_installations SET enabled = false WHERE id = :pid"),
            {"pid": alpha_plugin_id},
        )
        assert upd.rowcount == 0
        dele = db_beta.execute(
            text("DELETE FROM plugin_runs WHERE id = :rid"),
            {"rid": alpha_run_id},
        )
        assert dele.rowcount == 0
        with pytest.raises(DBAPIError):
            db_beta.execute(
                text(
                    "INSERT INTO plugin_installations "
                    "(id, workspace_id, user_id, slug, version, document, package_digest, enabled, configuration) "
                    "VALUES (:id, :ws, :uid, 'test-spoof', '1.0.0', '{}', 'digest', true, '{}')"
                ),
                {
                    "id": f"test-spoof-{uuid4().hex[:8]}",
                    "ws": ws_alpha,
                    "uid": plugins_rls_env["user_beta_id"],
                },
            )
        db_beta.rollback()
