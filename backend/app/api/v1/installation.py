# @moved-to backend/app/slices/platform/installation_routes.py
"""Forwarding shim for platform installation setup and provider routes."""

from app.slices.platform import (
    ProviderKey,
    SetupProgress,
    can_manage,
    disconnect,
    installation_admin,
    installation_router as router,
    list_providers,
    read_installation,
    save_key,
    test_connection,
    update_progress,
)

__all__ = [
    "router",
    "can_manage",
    "installation_admin",
    "ProviderKey",
    "SetupProgress",
    "read_installation",
    "update_progress",
    "list_providers",
    "save_key",
    "disconnect",
    "test_connection",
]
