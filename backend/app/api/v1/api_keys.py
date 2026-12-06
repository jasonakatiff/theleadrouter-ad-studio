# @moved-to backend/app/slices/platform/api_keys_routes.py
"""Forwarding shim for platform self-service API key routes."""

from app.slices.platform import (
    KeyCreate,
    KeyCreated,
    KeyList,
    KeyMetadata,
    KeyName,
    KeyResult,
    MAX_ACTIVE_KEYS,
    SettingsRoute,
    api_keys_router as router,
    create_key,
    iso,
    list_keys,
    owned_key,
    public_key,
    rename_key,
    revoke_key,
)

__all__ = [
    "router",
    "SettingsRoute",
    "MAX_ACTIVE_KEYS",
    "KeyName",
    "KeyCreate",
    "KeyMetadata",
    "KeyResult",
    "KeyCreated",
    "KeyList",
    "iso",
    "public_key",
    "owned_key",
    "list_keys",
    "create_key",
    "rename_key",
    "revoke_key",
]
