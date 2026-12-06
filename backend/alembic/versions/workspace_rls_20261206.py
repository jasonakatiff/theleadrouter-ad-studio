"""Add workspace_id across business tables, drop cross-slice FKs, and force PostgreSQL RLS.

Revision ID: workspace_rls_20261206
Revises: feedback_mirror_20261029
"""

from alembic import op
from sqlalchemy import inspect, text

from app.slices.rls import RLS_ENFORCED_TABLES, ensure_rls_foundation

revision = "workspace_rls_20261206"
down_revision = "feedback_mirror_20261029"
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
    for tbl in ADDITIVE_WORKSPACE_TABLES:
        if tbl not in existing_tables:
            continue
        bind.execute(text(f'DROP INDEX IF EXISTS "ix_{tbl}_workspace_id"'))
        bind.execute(text(f'ALTER TABLE "{tbl}" DROP COLUMN IF EXISTS workspace_id'))
