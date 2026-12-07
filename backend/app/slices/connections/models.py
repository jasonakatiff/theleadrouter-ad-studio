"""SQLAlchemy models owned by the connections vertical slice."""

from __future__ import annotations

import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship
from app.database import Base


def generate_uuid() -> str:
    return str(uuid.uuid4())


new_id = generate_uuid


class LeadRouterConnection(Base):
    __tablename__ = "leadrouter_connections"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_type = Column(String, nullable=False)
    account_name = Column(String, nullable=False)
    partner_id = Column(String, nullable=True)
    encrypted_api_key = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_leadrouter_connections_workspace_user"),
        CheckConstraint("account_type IN ('partner', 'organization')", name="ck_leadrouter_account_type"),
    )


class LeadRouterDefault(Base):
    __tablename__ = "leadrouter_defaults"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    connection_id = Column(String, ForeignKey("leadrouter_connections.id", ondelete="CASCADE"), nullable=False)
    resource_type = Column(String, nullable=False)
    resource_id = Column(String, nullable=False)
    campaign_id = Column(String, nullable=False)
    campaign = Column(JSON, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    __table_args__ = (
        UniqueConstraint("connection_id", "resource_type", "resource_id", name="uq_leadrouter_default"),
        CheckConstraint("resource_type IN ('brand', 'product', 'campaign')", name="ck_leadrouter_resource_type"),
    )


class GoogleAdsConnection(Base):
    """One connected Google Ads account, tokens encrypted at rest via Fernet
    (see app.core.token_encryption)."""
    __tablename__ = "google_ads_connections"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    customer_id = Column(String, nullable=False)  # Google Ads customer ID (no dashes)
    account_name = Column(String, nullable=True)
    encrypted_refresh_token = Column(Text, nullable=False)
    encrypted_access_token = Column(Text, nullable=True)
    access_token_expires_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User")


class MetaAdsConnection(Base):
    """One Meta Ads account authorized by a user OAuth grant."""
    __tablename__ = "meta_ads_connections"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    ad_account_id = Column(String, nullable=False)
    account_name = Column(String, nullable=True)
    encrypted_access_token = Column(Text, nullable=False)
    access_token_expires_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User")


class TikTokAdsConnection(Base):
    """One TikTok Marketing API advertiser connection, with OAuth tokens
    encrypted at rest through app.core.token_encryption."""
    __tablename__ = "tiktok_ads_connections"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    advertiser_id = Column(String, nullable=False)
    account_name = Column(String, nullable=True)
    encrypted_refresh_token = Column(Text, nullable=False)
    encrypted_access_token = Column(Text, nullable=True)
    access_token_expires_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User")


class AccountSyncJob(Base):
    __tablename__ = "account_sync_jobs"
    id = Column(String, primary_key=True, default=generate_uuid)
    workspace_id = Column(String, nullable=False)
    account_id = Column(String, nullable=False)
    resource = Column(String(32), nullable=False, server_default="campaigns")
    requested_by_user_id = Column(
        String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    membership_version = Column(Integer, nullable=False)
    grant_version = Column(Integer, nullable=False)
    connection_id = Column(
        String,
        ForeignKey("meta_ads_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    credential_owner_version = Column(Integer, nullable=False)
    available_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    status = Column(String(20), nullable=False, server_default="queued")
    attempts = Column(Integer, nullable=False, server_default="0")
    pages_fetched = Column(Integer, nullable=False, server_default="0")
    worker_id = Column(String(120), nullable=True)
    lease_token = Column(String, nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    error_code = Column(String(40), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "account_id"],
            ["workspace_accounts.workspace_id", "workspace_accounts.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id", "account_id", "id", name="uq_account_job_scope"
        ),
        CheckConstraint("resource = 'campaigns'", name="ck_account_job_resource"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','blocked')",
            name="ck_account_job_status",
        ),
        CheckConstraint(
            "attempts >= 0 AND pages_fetched >= 0", name="ck_account_job_counts"
        ),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR (status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_account_job_lease",
        ),
        Index(
            "uq_active_account_sync",
            "workspace_id",
            "account_id",
            "resource",
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
        Index("ix_account_sync_claim", "status", "created_at"),
    )


class AccountSnapshot(Base):
    __tablename__ = "account_snapshots"
    workspace_id = Column(String, primary_key=True)
    account_id = Column(String, primary_key=True)
    resource = Column(String(32), primary_key=True)
    generation_id = Column(String, nullable=False)
    items = Column(JSON, nullable=False)
    last_success_at = Column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "account_id"],
            ["workspace_accounts.workspace_id", "workspace_accounts.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "account_id", "generation_id"],
            [
                "account_sync_jobs.workspace_id",
                "account_sync_jobs.account_id",
                "account_sync_jobs.id",
            ],
            ondelete="CASCADE",
        ),
        CheckConstraint("resource = 'campaigns'", name="ck_account_snapshot_resource"),
    )


class ProviderConnection(Base):
    __tablename__ = "provider_connections"
    provider = Column(String(20), primary_key=True)
    encrypted_key = Column(Text, nullable=True)
    key_hint = Column(String(4), nullable=True)
    disabled = Column(Boolean, nullable=False, default=False)
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(32), nullable=False, default="saved_unverified")
    status_message = Column(String(300), nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    updated_by_user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    __table_args__ = (
        CheckConstraint("provider IN ('gemini','fal','kie')", name="ck_provider_name"),
        CheckConstraint("status IN ('not_configured','saved_unverified','connected','invalid','insufficient_credit','temporarily_unavailable')", name="ck_provider_status"),
    )
