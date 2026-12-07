"""Real PostgreSQL Row-Level Security (RLS) enforcement and pool-isolation tests."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.slices.rls import (
    RLS_ENFORCED_TABLES,
    RLS_ROLE,
    activate_workspace_rls,
    audit_database_rls,
    ensure_rls_foundation,
)


def _isolated_engine():
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/test_"):
        pytest.skip("Requires isolated localhost test_* PostgreSQL database")  # skip-reason: #0
    return create_engine(url, pool_size=1, max_overflow=0)


def test_rls_foundation_enforces_workspace_isolation_against_raw_sql_and_resets_pool():
    engine = _isolated_engine()
    SessionFactory = sessionmaker(bind=engine)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS test_rls_brands (
                    id VARCHAR(64) PRIMARY KEY,
                    workspace_id VARCHAR(64) NOT NULL,
                    name TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(text("TRUNCATE TABLE test_rls_brands"))
        ensure_rls_foundation(conn, extra_tables=("test_rls_brands",))
        assert audit_database_rls(conn, ("test_rls_brands",)) == []
        missing = audit_database_rls(conn, ("test_rls_brands", "test_nonexistent_rls_table"))
        assert any("test_nonexistent_rls_table" in item for item in missing)

    try:
        with SessionFactory() as db_a:
            activate_workspace_rls(db_a, "test-ws-alpha")
            db_a.execute(
                text(
                    "INSERT INTO test_rls_brands (id, workspace_id, name) "
                    "VALUES ('test-brand-alpha', 'test-ws-alpha', 'test-Alpha')"
                )
            )
            db_a.commit()

        with SessionFactory() as db_b:
            activate_workspace_rls(db_b, "test-ws-beta")
            db_b.execute(
                text(
                    "INSERT INTO test_rls_brands (id, workspace_id, name) "
                    "VALUES ('test-brand-beta', 'test-ws-beta', 'test-Beta')"
                )
            )
            db_b.commit()

        # 1. Raw unscoped SELECT/UPDATE/DELETE inside Workspace Alpha cannot see or mutate Beta
        with SessionFactory() as db_a:
            activate_workspace_rls(db_a, "test-ws-alpha")
            rows = db_a.execute(text("SELECT id, workspace_id FROM test_rls_brands")).fetchall()
            assert rows == [("test-brand-alpha", "test-ws-alpha")]

            upd = db_a.execute(
                text("UPDATE test_rls_brands SET name = 'hijacked' WHERE id = 'test-brand-beta'")
            )
            assert upd.rowcount == 0

            dele = db_a.execute(
                text("DELETE FROM test_rls_brands WHERE id = 'test-brand-beta'")
            )
            assert dele.rowcount == 0

            with pytest.raises(DBAPIError):
                db_a.execute(
                    text(
                        "INSERT INTO test_rls_brands (id, workspace_id, name) "
                        "VALUES ('test-spoof', 'test-ws-beta', 'test-Spoof')"
                    )
                )
            db_a.rollback()

        # 2. Pooled connection reuse with adstudio_app role and NO workspace context fails closed
        with SessionFactory() as db_unscoped:
            db_unscoped.execute(text(f"SET LOCAL ROLE {RLS_ROLE}"))
            leaked = db_unscoped.execute(text("SELECT id FROM test_rls_brands")).fetchall()
            assert leaked == []
            with pytest.raises(DBAPIError):
                db_unscoped.execute(
                    text(
                        "INSERT INTO test_rls_brands (id, workspace_id, name) "
                        "VALUES ('test-unscoped', 'test-ws-alpha', 'test-FailClosed')"
                    )
                )
            db_unscoped.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS test_rls_brands CASCADE"))
        engine.dispose()


def test_rls_persists_across_commit_and_non_superuser_login_fails_closed():
    from app.slices.rls import RLS_SYSTEM_ROLE, activate_system_rls

    engine = _isolated_engine()
    SessionFactory = sessionmaker(bind=engine)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS test_rls_commit_guard (
                    id VARCHAR(64) PRIMARY KEY,
                    workspace_id VARCHAR(64) NOT NULL,
                    name TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(text("TRUNCATE TABLE test_rls_commit_guard"))
        ensure_rls_foundation(conn, extra_tables=("test_rls_commit_guard",))
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'test_rls_login') THEN
                        CREATE ROLE test_rls_login NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS INHERIT;
                    END IF;
                END $$;
                """
            )
        )
        conn.execute(text(f"GRANT {RLS_ROLE} TO test_rls_login"))
        conn.execute(text(f"GRANT {RLS_SYSTEM_ROLE} TO test_rls_login"))
        conn.execute(text("GRANT test_rls_login TO CURRENT_USER"))

    try:
        with SessionFactory() as db_seed:
            activate_system_rls(db_seed)
            db_seed.execute(
                text(
                    "INSERT INTO test_rls_commit_guard (id, workspace_id, name) VALUES "
                    "('test-a', 'test-ws-alpha', 'Alpha'), ('test-b', 'test-ws-beta', 'Beta')"
                )
            )
            db_seed.commit()

        # 1. After db.commit(), subsequent transactions on the same Session stay locked to ws-alpha
        with SessionFactory() as db_alpha:
            activate_workspace_rls(db_alpha, "test-ws-alpha")
            db_alpha.execute(
                text("UPDATE test_rls_commit_guard SET name = 'Alpha-v2' WHERE id = 'test-a'")
            )
            db_alpha.commit()

            active_role = db_alpha.execute(text("SELECT current_user")).scalar()
            active_ws = db_alpha.execute(
                text("SELECT current_setting('app.current_workspace_id', true)")
            ).scalar()
            assert active_role == RLS_ROLE
            assert active_ws == "test-ws-alpha"

            visible = db_alpha.execute(
                text("SELECT id FROM test_rls_commit_guard ORDER BY id")
            ).scalars().all()
            assert visible == ["test-a"]

            with pytest.raises(DBAPIError):
                db_alpha.execute(
                    text(
                        "INSERT INTO test_rls_commit_guard (id, workspace_id, name) "
                        "VALUES ('test-leak', 'test-ws-beta', 'Leak')"
                    )
                )
            db_alpha.rollback()

        # 2. Non-superuser login role granted both roles fails closed until explicit activation
        with SessionFactory() as db_login:
            db_login.execute(text("SET LOCAL ROLE test_rls_login"))
            unactivated = db_login.execute(
                text("SELECT id FROM test_rls_commit_guard")
            ).scalars().all()
            assert unactivated == []
            db_login.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS test_rls_commit_guard CASCADE"))
            conn.execute(text("DROP ROLE IF EXISTS test_rls_login"))
        engine.dispose()


def test_clear_rls_context_recovers_cleanly_after_aborted_statement():
    from app.slices.rls import clear_rls_context

    engine = _isolated_engine()
    SessionFactory = sessionmaker(bind=engine)
    with engine.begin() as conn:
        ensure_rls_foundation(conn)

    try:
        db = SessionFactory()
        activate_workspace_rls(db, "test-ws-alpha")
        with pytest.raises(DBAPIError):
            db.execute(text("SELECT 1 / 0"))
        assert db.in_transaction() is True

        # Must recover cleanly without InFailedSqlTransaction / PendingRollbackError
        clear_rls_context(db)
        assert db.in_transaction() is False
        db.close()
    finally:
        engine.dispose()


def test_all_49_workspace_tables_enforce_forced_rls_in_live_postgres():
    from app.database import Base
    import app.models  # noqa: F401

    assert len(RLS_ENFORCED_TABLES) == 49
    engine = _isolated_engine()
    try:
        with engine.begin() as conn:
            Base.metadata.create_all(bind=conn)
            ensure_rls_foundation(conn)
            findings = audit_database_rls(conn, RLS_ENFORCED_TABLES)
            assert findings == [], findings
    finally:
        engine.dispose()

