"""Add delivery_mutations, external managed_ads adoption columns, and creative_assets custom_tags.

Revision ID: agent_automation_api_20261213
Revises: meta_creative_metrics_20261206
"""

from alembic import op
import sqlalchemy as sa

revision = "agent_automation_api_20261213"
down_revision = "meta_creative_metrics_20261206"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "delivery_mutations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column(
            "owner_id",
            sa.String(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            sa.String(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("account_id", sa.String(length=80), nullable=False),
        sa.Column("object_type", sa.String(length=24), nullable=False),
        sa.Column("object_id", sa.String(length=80), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default="confirmed",
        ),
        sa.Column("request_key", sa.String(length=160), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("previous_status", sa.String(length=80), nullable=True),
        sa.Column("new_status", sa.String(length=80), nullable=True),
        sa.Column("previous_budget_minor", sa.BigInteger(), nullable=True),
        sa.Column("new_budget_minor", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "owner_id", "request_key", name="uq_delivery_mutation_request"
        ),
        sa.CheckConstraint(
            "platform IN ('meta','google','tiktok')",
            name="ck_delivery_mutation_platform",
        ),
        sa.CheckConstraint(
            "object_type IN ('ad','adset','campaign')",
            name="ck_delivery_mutation_object_type",
        ),
        sa.CheckConstraint(
            "action IN ('status_update','budget_update')",
            name="ck_delivery_mutation_action",
        ),
        sa.CheckConstraint(
            "status IN ('pending','confirmed','uncertain')",
            name="ck_delivery_mutation_status",
        ),
    )
    op.create_index(
        "ix_delivery_mutations_account_object",
        "delivery_mutations",
        ["platform", "account_id", "object_id", "created_at"],
    )

    op.alter_column(
        "managed_ads",
        "job_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )
    op.add_column(
        "managed_ads",
        sa.Column(
            "source_kind",
            sa.String(length=24),
            nullable=False,
            server_default="delivery_queue",
        ),
    )
    op.add_column(
        "managed_ads",
        sa.Column(
            "binding_revision",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "managed_ads",
        sa.Column(
            "linked_by_id",
            sa.String(),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_managed_ads_linked_by_id"),
            nullable=True,
        ),
    )
    op.add_column(
        "managed_ads",
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_managed_ad_source_kind",
        "managed_ads",
        "source_kind IN ('delivery_queue', 'external_adopted')",
    )

    op.add_column(
        "delivery_syncs",
        sa.Column("backfill_since", sa.Date(), nullable=True),
    )
    op.add_column(
        "delivery_syncs",
        sa.Column("backfill_requested_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "creative_assets",
        sa.Column(
            "custom_tags",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )


def downgrade():
    conn = op.get_bind()
    adopted_count = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM managed_ads WHERE job_id IS NULL OR source_kind = 'external_adopted'"
        )
    ).scalar_one()
    if adopted_count:
        raise RuntimeError(
            f"Cannot downgrade agent_automation_api_20261213 while {adopted_count} "
            "externally adopted managed_ads row(s) exist (job_id IS NULL). "
            "Remove or migrate adopted rows explicitly before downgrading."
        )

    op.drop_column("creative_assets", "custom_tags")
    op.drop_column("delivery_syncs", "backfill_requested_at")
    op.drop_column("delivery_syncs", "backfill_since")

    op.drop_constraint("ck_managed_ad_source_kind", "managed_ads", type_="check")
    op.drop_column("managed_ads", "linked_at")
    op.drop_column("managed_ads", "linked_by_id")
    op.drop_column("managed_ads", "binding_revision")
    op.drop_column("managed_ads", "source_kind")
    op.alter_column(
        "managed_ads",
        "job_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    op.drop_index(
        "ix_delivery_mutations_account_object", table_name="delivery_mutations"
    )
    op.drop_table("delivery_mutations")
