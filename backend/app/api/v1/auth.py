# @moved-to backend/app/slices/platform/auth_routes.py
"""Forwarding shim for platform authentication routes."""

from app.slices.platform import (
    auth_router as router,
    get_current_user_info,
    login,
    login_json,
    logout,
    refresh_token,
    register,
    update_current_user,
)

__all__ = [
    "router",
    "register",
    "login",
    "login_json",
    "refresh_token",
    "logout",
    "get_current_user_info",
    "update_current_user",
]
