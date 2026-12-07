"""SQLAlchemy models owned by the plugins vertical slice."""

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


class PluginInstallation(Base):
    __tablename__ = "plugin_installations"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    slug = Column(String, nullable=False)
    version = Column(String, nullable=False)
    document = Column(JSON, nullable=False)
    package_digest = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    configuration = Column(JSON, nullable=False, default=dict)
    worker_key_hash = Column(String, nullable=True, unique=True)
    worker_key_prefix = Column(String, nullable=True)
    worker_key_expires_at = Column(DateTime(timezone=True), nullable=True)
    worker_last_seen_at = Column(DateTime(timezone=True), nullable=True)
    worker_generation = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    archived_at = Column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", "slug", "version", name="uq_plugin_release"),
    )


class PluginRun(Base):
    __tablename__ = "plugin_runs"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    id = Column(String, primary_key=True, default=generate_uuid)
    installation_id = Column(String, ForeignKey("plugin_installations.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id = Column(String, nullable=False)
    input_digest = Column(String, nullable=False)
    package_digest = Column(String, nullable=False)
    inputs = Column(JSON, nullable=False)
    configuration = Column(JSON, nullable=False)
    status = Column(String, nullable=False)
    output = Column(JSON, nullable=True)
    error = Column(String, nullable=True)
    lease_hash = Column(String, nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    worker_generation = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("installation_id", "request_id", name="uq_plugin_run_request"),
        CheckConstraint("status IN ('queued','running','succeeded','failed','cancelled','expired')", name="ck_plugin_run_status"),
    )
