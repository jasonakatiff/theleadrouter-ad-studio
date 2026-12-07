"""Store creative funnel, video retention, and Meta ranking metrics on ad_insights.

Revision ID: meta_creative_metrics_20261206
Revises: feedback_mirror_20261029
"""

from alembic import op
import sqlalchemy as sa

revision = "meta_creative_metrics_20261206"
down_revision = "feedback_mirror_20261029"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ad_insights", sa.Column("extra_metrics", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("ad_insights", "extra_metrics")
