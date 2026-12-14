"""Both previously released database histories remain upgradeable."""

from pathlib import Path
import os
import subprocess
import sys

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text


def test_public_cutover_joins_both_released_migration_histories():
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == ["workspace_rls_20261206"]
    ancestors = {revision.revision for revision in scripts.walk_revisions()}
    assert {"analytics_20260911", "bw_install_001"} <= ancestors
    # The cutover merge is no longer the head, but it must still join both histories.
    cutover = scripts.get_revision("public_cutover_20260912")
    assert set(cutover.down_revision) == {"analytics_20260911", "bw_install_001"}


@pytest.mark.parametrize("baseline,revision", [("installer", "bw_install_001"), ("hosted", "analytics_20260911")])
def test_released_schema_upgrade_preserves_existing_records(baseline, revision):
    backend = Path(__file__).resolve().parents[2]
    url = os.environ["TEST_CUTOVER_UPGRADE_URL"]
    engine = create_engine(url)
    assert engine.url.host in {"localhost", "127.0.0.1"}
    assert engine.url.database.startswith("test_")
    fixture = backend / "tests/integration/fixtures/cutover" / f"{baseline}.sql"
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
        connection.exec_driver_sql(fixture.read_text())
        connection.execute(text("INSERT INTO users (id,email,name,hashed_password,is_active,is_superuser) VALUES ('test-owner','test-owner@example.com','test-owner','test-preserved-password-hash',true,true)"))
        connection.execute(text("INSERT INTO generated_ads (id,image_url,media_type) VALUES ('test-ad','https://media.example.com/test-original.png','image')"))
        connection.execute(text("INSERT INTO google_ads_connections (id,user_id,customer_id,encrypted_refresh_token,is_active) VALUES ('test-google','test-owner','123','test-preserved-ciphertext',true)"))
        if baseline == "installer":
            connection.execute(text("INSERT INTO installation_state (id,installation_id,initialized,setup_status,setup_step) VALUES (1,'test-installation',true,'complete','welcome')"))
            connection.execute(text("INSERT INTO provider_connections (provider,encrypted_key,key_hint,disabled,version,status) VALUES ('fal','test-provider-ciphertext','test',false,1,'saved_unverified')"))
        config = Config(str(backend / "alembic.ini"))
        config.set_main_option("script_location", str(backend / "alembic"))
        config.attributes["connection"] = connection
        command.stamp(config, revision)
    for _ in range(2):
        result = subprocess.run(
            [sys.executable, "-c", "from startup import bootstrap_database; bootstrap_database()"],
            cwd=backend,
            env={**os.environ, "DATABASE_URL": url, "ADMIN_EMAIL": "", "ADMIN_PASSWORD": ""},
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "workspace_rls_20261206"
        assert connection.execute(text("SELECT id,hashed_password FROM users")).one() == ("test-owner", "test-preserved-password-hash")
        assert connection.execute(text("SELECT image_url FROM generated_ads WHERE id='test-ad'")).scalar_one() == "https://media.example.com/test-original.png"
        assert connection.execute(text("SELECT encrypted_refresh_token FROM google_ads_connections WHERE id='test-google'")).scalar_one() == "test-preserved-ciphertext"
        assert connection.execute(text("SELECT initialized,setup_status FROM installation_state")).one() == (True, "complete")
        assert {"analytics_ads", "creative_assets", "provider_connections"} <= set(inspect(connection).get_table_names())
        if baseline == "installer":
            assert connection.execute(text("SELECT encrypted_key FROM provider_connections WHERE provider='fal'")).scalar_one() == "test-provider-ciphertext"
            assert connection.execute(text("SELECT count(*) FROM creative_assets WHERE generated_ad_id='test-ad'")).scalar_one() == 1
    # Seed a pre-existing queue-launched ManagedAd and verify row-level preservation across downgrade/upgrade
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO delivery_jobs (id,request_key,request_hash,owner_id,account_id,name,kind,payload,status,stage) "
                "VALUES ('test-job-rt','rt-key','rt-hash','test-owner','act_111','RT Job','launch','{}','succeeded','complete')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO managed_ads (id,job_id,owner_id,account_id,fb_ad_id,fb_adset_id,fb_creative_id,name) "
                "VALUES ('test-mad-rt','test-job-rt','test-owner','act_111','777001','777002','777003','Preserved Ad')"
            )
        )
    # Verify latest migration round-trips cleanly (upgrade -> downgrade -1 -> upgrade) with zero data loss on existing rows
    with engine.begin() as connection:
        config = Config(str(backend / "alembic.ini"))
        config.set_main_option("script_location", str(backend / "alembic"))
        config.attributes["connection"] = connection
        command.downgrade(config, "-1")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "agent_automation_api_20261213"
        assert connection.execute(text("SELECT job_id, fb_ad_id, name FROM managed_ads WHERE id='test-mad-rt'")).one() == ("test-job-rt", "777001", "Preserved Ad")
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "workspace_rls_20261206"
        assert connection.execute(text("SELECT job_id, source_kind, fb_ad_id, name FROM managed_ads WHERE id='test-mad-rt'")).one() == ("test-job-rt", "delivery_queue", "777001", "Preserved Ad")
        if baseline == "installer":
            assert connection.execute(text("SELECT count(*) FROM creative_assets WHERE generated_ad_id='test-ad'")).scalar_one() == 1

    # Verify downgrade refuses safely with explicit diagnostic when an external_adopted row (job_id IS NULL) exists
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO managed_ads (id,job_id,source_kind,owner_id,account_id,fb_ad_id,fb_adset_id,fb_creative_id,name) "
                "VALUES ('test-mad-adopted',NULL,'external_adopted','test-owner','act_111','777999','777002','777003','Adopted Ad')"
            )
        )
    with pytest.raises(RuntimeError, match="externally adopted"):
        with engine.begin() as connection:
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "alembic"))
            config.attributes["connection"] = connection
            command.downgrade(config, "meta_creative_metrics_20261206")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "workspace_rls_20261206"
        assert connection.execute(text("SELECT fb_ad_id FROM managed_ads WHERE id='test-mad-adopted'")).scalar_one() == "777999"
    engine.dispose()


def test_workspace_rls_downgrade_restores_legacy_unique_constraints_and_reupgrades():
    backend = Path(__file__).resolve().parents[2]
    url = os.environ["TEST_CUTOVER_UPGRADE_URL"]
    engine = create_engine(url)
    assert engine.url.host in {"localhost", "127.0.0.1"}
    assert engine.url.database.startswith("test_")
    fixture = backend / "tests/integration/fixtures/cutover/hosted.sql"

    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
        connection.exec_driver_sql(fixture.read_text())
        connection.execute(
            text(
                "INSERT INTO users (id,email,name,hashed_password,is_active,is_superuser) "
                "VALUES ('test-dg-owner','test-dg@example.com','test-dg','test-hash',true,true)"
            )
        )
        config = Config(str(backend / "alembic.ini"))
        config.set_main_option("script_location", str(backend / "alembic"))
        config.attributes["connection"] = connection
        command.stamp(config, "analytics_20260911")
        command.upgrade(config, "workspace_rls_20261206")
        command.downgrade(config, "feedback_mirror_20261029")

        # Legacy ON CONFLICT ON CONSTRAINT uq_delivery_sync must remain valid after downgrade
        connection.execute(
            text(
                "INSERT INTO delivery_syncs (id, owner_id, account_id, kind) "
                "VALUES ('test-sync-1', 'test-dg-owner', 'act_111', 'status') "
                "ON CONFLICT ON CONSTRAINT uq_delivery_sync DO NOTHING"
            )
        )
        inspector = inspect(connection)
        for tbl, cname in (
            ("delivery_syncs", "uq_delivery_sync"),
            ("delivery_jobs", "uq_delivery_submission"),
            ("managed_ads", "uq_managed_facebook_ad"),
            ("plugin_installations", "uq_plugin_release"),
        ):
            uc_names = {uc["name"] for uc in inspector.get_unique_constraints(tbl)}
            assert cname in uc_names, f"{tbl} missing {cname} after downgrade: {uc_names}"

        vert_indexes = {idx["name"]: idx["unique"] for idx in inspector.get_indexes("verticals")}
        assert vert_indexes.get("ix_verticals_name") is True

        # Re-upgrade back to head must succeed cleanly
        command.upgrade(config, "workspace_rls_20261206")
    engine.dispose()
