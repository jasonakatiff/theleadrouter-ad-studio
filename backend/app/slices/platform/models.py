"""SQLAlchemy models owned by the platform vertical slice."""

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


user_roles = Table(
    'user_roles',
    Base.metadata,
    Column('user_id', String, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
    Column('role_id', String, ForeignKey('roles.id', ondelete='CASCADE'), primary_key=True),
    Column('created_at', DateTime(timezone=True), server_default=func.now())
)


role_permissions = Table(
    'role_permissions',
    Base.metadata,
    Column('role_id', String, ForeignKey('roles.id', ondelete='CASCADE'), primary_key=True),
    Column('permission_id', String, ForeignKey('permissions.id', ondelete='CASCADE'), primary_key=True),
    Column('created_at', DateTime(timezone=True), server_default=func.now())
)


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=generate_uuid)
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    name = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    roles = relationship("Role", secondary=user_roles, back_populates="users")
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")

    def has_permission(self, permission_name: str) -> bool:
        """Check if user has a specific permission through any of their roles"""
        if self.is_superuser:
            return True
        for role in self.roles:
            for permission in role.permissions:
                if permission.name == permission_name:
                    return True
        return False

    def has_role(self, role_name: str) -> bool:
        """Check if user has a specific role"""
        if self.is_superuser:
            return True
        return any(role.name == role_name for role in self.roles)


class Role(Base):
    __tablename__ = "roles"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String, unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    users = relationship("User", secondary=user_roles, back_populates="roles")
    permissions = relationship("Permission", secondary=role_permissions, back_populates="roles")


class Permission(Base):
    __tablename__ = "permissions"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String, unique=True, nullable=False)  # e.g., "brands:create", "ads:delete"
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    roles = relationship("Role", secondary=role_permissions, back_populates="permissions")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # SHA-256 hash of the raw token — the raw value only ever lives in the
    # client's storage, so a database read cannot mint a valid session.
    token_hash = Column(String, unique=True, nullable=True, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="refresh_tokens")


class ApiKey(Base):
    """Machine-to-machine key (e.g. the Hermes Telegram bot). Hashed at rest —
    the plaintext key is shown once at creation time and never stored or logged."""
    __tablename__ = "api_keys"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String, nullable=False)
    key_hash = Column(String, unique=True, nullable=False, index=True)
    # Platform keys and legacy bot keys use distinct, enforced scope sets.
    scopes = Column(JSON, nullable=False, default=list)
    created_by_user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    key_prefix = Column(String(20), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    created_by = relationship("User")


class Workspace(Base):
    __tablename__ = "workspaces"
    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(120), nullable=False)
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    workspace_id = Column(
        String, ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role = Column(String(32), nullable=False)
    is_active = Column(Boolean, nullable=False, server_default="true")
    version = Column(Integer, nullable=False, server_default="1")
    __table_args__ = (
        CheckConstraint(
            "role IN ('viewer','creative_editor','buyer','publisher','admin')",
            name="ck_workspace_member_role",
        ),
        CheckConstraint("version > 0", name="ck_workspace_member_version"),
    )


class WorkspaceAccount(Base):
    __tablename__ = "workspace_accounts"
    id = Column(String, primary_key=True, default=generate_uuid)
    workspace_id = Column(
        String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    provider = Column(String(20), nullable=False, server_default="meta")
    external_account_id = Column(String(100), nullable=False)
    meta_connection_id = Column(
        String,
        ForeignKey("meta_ads_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_workspace_account_scope"),
        UniqueConstraint(
            "workspace_id",
            "provider",
            "external_account_id",
            name="uq_workspace_provider_account",
        ),
        CheckConstraint("provider = 'meta'", name="ck_workspace_account_provider"),
    )


class WorkspaceAccountGrant(Base):
    __tablename__ = "workspace_account_grants"
    workspace_id = Column(String, primary_key=True)
    account_id = Column(String, primary_key=True)
    user_id = Column(String, primary_key=True)
    can_sync = Column(Boolean, nullable=False, server_default="false")
    is_active = Column(Boolean, nullable=False, server_default="true")
    version = Column(Integer, nullable=False, server_default="1")
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "account_id"],
            ["workspace_accounts.workspace_id", "workspace_accounts.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("version > 0", name="ck_workspace_grant_version"),
    )


class WorkspaceAuditEvent(Base):
    __tablename__ = "workspace_audit_events"
    id = Column(String, primary_key=True, default=generate_uuid)
    workspace_id = Column(
        String,
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id = Column(
        String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action = Column(String(64), nullable=False)
    resource_id = Column(String, nullable=False)
    details = Column(JSON, nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserTheme(Base):
    __tablename__ = "user_themes"
    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    document = Column(JSON, nullable=False)
    github_url = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class InstallationState(Base):
    __tablename__ = "installation_state"
    id = Column(Integer, primary_key=True)
    installation_id = Column(String, nullable=False, unique=True, default=generate_uuid)
    initialized = Column(Boolean, nullable=False, default=False)
    setup_status = Column(String(20), nullable=False, default="pending")
    setup_step = Column(String(20), nullable=False, default="welcome")
    worker_heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_installation_singleton"),
        CheckConstraint("setup_status IN ('pending','in_progress','deferred','complete')", name="ck_installation_status"),
        CheckConstraint("setup_step IN ('welcome','providers','brand','create')", name="ck_installation_step"),
    )
