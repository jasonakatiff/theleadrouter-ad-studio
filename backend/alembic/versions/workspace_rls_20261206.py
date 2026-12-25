"""Add workspace_id across business tables, drop cross-slice FKs, and force PostgreSQL RLS.

Revision ID: workspace_rls_20261206
Revises: agent_automation_api_20261213
"""

from alembic import op
from sqlalchemy import inspect, text

from app.slices.rls import RLS_ENFORCED_TABLES, ensure_rls_foundation

revision = "workspace_rls_20261206"
down_revision = "agent_automation_api_20261213"
branch_labels = None
depends_on = None

ADDITIVE_WORKSPACE_TABLES = (
    "ad_insights",
    "ad_styles",
    "analytics_accounts",
    "analytics_ads",
    "analytics_audit",
    "analytics_insights",
    "analytics_sources",
    "analytics_staged_rows",
    "api_usage_logs",
    "brand_profiles",
    "brand_scraped_ads",
    "brand_scrapes",
    "brands",
    "campaign_presets",
    "creative_assets",
    "creative_events",
    "customer_profiles",
    "delivery_jobs",
    "delivery_mutations",
    "delivery_notifications",
    "delivery_post_attempts",
    "delivery_staged_insights",
    "delivery_syncs",
    "facebook_ads",
    "facebook_adsets",
    "facebook_campaigns",
    "facebook_pages",
    "generated_ads",
    "google_ads_connections",
    "keyword_blacklist",
    "leadrouter_connections",
    "leadrouter_defaults",
    "managed_ads",
    "meta_ads_connections",
    "page_blacklist",
    "plugin_installations",
    "plugin_runs",
    "products",
    "prompts",
    "saved_searches",
    "scraped_ads",
    "search_logs",
    "tiktok_ads_connections",
    "verticals",
    "winning_ads",
)

DROPPED_CROSS_SLICE_FK_COLUMNS = (
    ("generated_ads", "brand_id"),
    ("generated_ads", "product_id"),
    ("delivery_jobs", "creative_asset_id"),
    ("delivery_jobs", "generated_ad_id"),
    ("managed_ads", "creative_asset_id"),
    ("managed_ads", "generated_ad_id"),
    ("analytics_ads", "creative_asset_id"),
)

WORKSPACE_SCOPED_UNIQUES = (
    ("verticals", ("name",), "uq_verticals_workspace_name", ("workspace_id", "name")),
    (
        "facebook_pages",
        ("page_name",),
        "uq_facebook_pages_workspace_page_name",
        ("workspace_id", "page_name"),
    ),
    (
        "page_blacklist",
        ("page_name",),
        "uq_page_blacklist_workspace_page_name",
        ("workspace_id", "page_name"),
    ),
    (
        "keyword_blacklist",
        ("keyword",),
        "uq_keyword_blacklist_workspace_keyword",
        ("workspace_id", "keyword"),
    ),
    (
        "scraped_ads",
        ("external_id",),
        "uq_scraped_ads_workspace_external_id",
        ("workspace_id", "external_id"),
    ),
    (
        "scraped_ads",
        ("content_hash",),
        "uq_scraped_ads_workspace_content_hash",
        ("workspace_id", "content_hash"),
    ),
    (
        "leadrouter_connections",
        ("user_id",),
        "uq_leadrouter_connections_workspace_user",
        ("workspace_id", "user_id"),
    ),
    (
        "plugin_installations",
        ("user_id", "slug", "version"),
        "uq_plugin_release",
        ("workspace_id", "user_id", "slug", "version"),
    ),
    (
        "delivery_jobs",
        ("owner_id", "request_key"),
        "uq_delivery_submission",
        ("workspace_id", "owner_id", "request_key"),
    ),
    (
        "delivery_mutations",
        ("owner_id", "request_key"),
        "uq_delivery_mutation_request",
        ("workspace_id", "owner_id", "request_key"),
    ),
    (
        "managed_ads",
        ("account_id", "fb_ad_id"),
        "uq_managed_facebook_ad",
        ("workspace_id", "account_id", "fb_ad_id"),
    ),
    (
        "delivery_syncs",
        ("owner_id", "account_id", "kind"),
        "uq_delivery_sync",
        ("workspace_id", "owner_id", "account_id", "kind"),
    ),
)


def upgrade():
    bind = op.get_bind()
    existing_tables = set(inspect(bind).get_table_names())

    for tbl in ADDITIVE_WORKSPACE_TABLES:
        if tbl not in existing_tables:
            continue
        bind.execute(
            text(
                f'ALTER TABLE "{tbl}" '
                f"ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(64) NOT NULL DEFAULT 'default'"
            )
        )
        bind.execute(
            text(
                f'CREATE INDEX IF NOT EXISTS "ix_{tbl}_workspace_id" ON "{tbl}" (workspace_id)'
            )
        )

    inspector = inspect(bind)
    for tbl, col in DROPPED_CROSS_SLICE_FK_COLUMNS:
        if tbl not in existing_tables:
            continue
        for fk in inspector.get_foreign_keys(tbl):
            if fk.get("constrained_columns") == [col] and fk.get("name"):
                fk_name = fk["name"]
                bind.execute(text(f'ALTER TABLE "{tbl}" DROP CONSTRAINT IF EXISTS "{fk_name}"'))

    inspector = inspect(bind)
    for tbl, old_cols, constraint_name, new_cols in WORKSPACE_SCOPED_UNIQUES:
        if tbl not in existing_tables:
            continue
        for uc in inspector.get_unique_constraints(tbl):
            uc_name = uc.get("name")
            uc_cols = tuple(uc.get("column_names") or ())
            if uc_name and uc_cols == old_cols:
                bind.execute(text(f'ALTER TABLE "{tbl}" DROP CONSTRAINT IF EXISTS "{uc_name}"'))
        for idx in inspector.get_indexes(tbl):
            idx_name = idx.get("name")
            idx_cols = tuple(idx.get("column_names") or ())
            if idx_name and idx.get("unique") and idx_cols == old_cols:
                bind.execute(text(f'ALTER TABLE "{tbl}" DROP CONSTRAINT IF EXISTS "{idx_name}"'))
                bind.execute(text(f'DROP INDEX IF EXISTS "{idx_name}"'))
                if len(old_cols) == 1 and idx_name.startswith("ix_"):
                    col_sql = old_cols[0]
                    bind.execute(
                        text(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{tbl}" ({col_sql})')
                    )
        has_new = bind.execute(
            text(
                """
                SELECT 1
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE n.nspname = current_schema()
                  AND t.relname = :tbl
                  AND c.conname = :cname
                """
            ),
            {"tbl": tbl, "cname": constraint_name},
        ).scalar()
        if not has_new:
            cols_sql = ", ".join(new_cols)
            bind.execute(
                text(
                    f'ALTER TABLE "{tbl}" ADD CONSTRAINT "{constraint_name}" UNIQUE ({cols_sql})'
                )
            )

    ensure_rls_foundation(bind)


def downgrade():
    bind = op.get_bind()
    existing_tables = set(inspect(bind).get_table_names())
    for tbl in RLS_ENFORCED_TABLES:
        if tbl not in existing_tables:
            continue
        bind.execute(text(f'DROP POLICY IF EXISTS workspace_isolation ON "{tbl}"'))
        bind.execute(text(f'DROP POLICY IF EXISTS system_maintenance ON "{tbl}"'))
        bind.execute(text(f'ALTER TABLE "{tbl}" NO FORCE ROW LEVEL SECURITY'))
        bind.execute(text(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY'))
    for tbl, old_cols, constraint_name, _new_cols in WORKSPACE_SCOPED_UNIQUES:
        if tbl not in existing_tables:
            continue
        bind.execute(text(f'ALTER TABLE "{tbl}" DROP CONSTRAINT IF EXISTS "{constraint_name}"'))
        if constraint_name in {
            "uq_plugin_release",
            "uq_delivery_submission",
            "uq_delivery_mutation_request",
            "uq_managed_facebook_ad",
            "uq_delivery_sync",
        }:
            cols_sql = ", ".join(old_cols)
            bind.execute(
                text(
                    f'ALTER TABLE "{tbl}" ADD CONSTRAINT "{constraint_name}" UNIQUE ({cols_sql})'
                )
            )
        elif tbl == "leadrouter_connections":
            bind.execute(
                text(
                    'ALTER TABLE "leadrouter_connections" '
                    'ADD CONSTRAINT "leadrouter_connections_user_id_key" UNIQUE (user_id)'
                )
            )
        elif len(old_cols) == 1:
            col_sql = old_cols[0]
            idx_name = f"ix_{tbl}_{col_sql}"
            bind.execute(text(f'DROP INDEX IF EXISTS "{idx_name}"'))
            bind.execute(
                text(f'CREATE UNIQUE INDEX IF NOT EXISTS "{idx_name}" ON "{tbl}" ({col_sql})')
            )
    for tbl in ADDITIVE_WORKSPACE_TABLES:
        if tbl not in existing_tables:
            continue
        bind.execute(text(f'DROP INDEX IF EXISTS "ix_{tbl}_workspace_id"'))
        bind.execute(text(f'ALTER TABLE "{tbl}" DROP COLUMN IF EXISTS workspace_id'))
