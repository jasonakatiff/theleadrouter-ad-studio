# @moved-to backend/app/slices/platform/users_routes.py
"""Forwarding shim for platform user, role, and permission administration routes."""

from app.slices.platform import (
    create_permission,
    create_role,
    delete_role,
    delete_user,
    get_user,
    list_permissions,
    list_roles,
    list_users,
    update_role_permissions,
    update_user,
    update_user_roles,
    users_router as router,
)

__all__ = [
    "router",
    "list_users",
    "get_user",
    "update_user",
    "delete_user",
    "update_user_roles",
    "list_roles",
    "create_role",
    "delete_role",
    "update_role_permissions",
    "list_permissions",
    "create_permission",
]
