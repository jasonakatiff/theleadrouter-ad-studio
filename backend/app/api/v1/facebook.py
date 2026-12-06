# @moved-to backend/app/slices/delivery/routes_facebook.py
"""Compatibility shim forwarding legacy Facebook routes to app.slices.delivery."""

from app.core.config import settings
from app.slices.delivery import (
    PROVIDER,
    SelectMetaAccountRequest,
    facebook_router as router,
    get_facebook_service,
    raise_if_budget_busy,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "PROVIDER",
    "SelectMetaAccountRequest",
    "capture_exception",
    "get_facebook_service",
    "raise_if_budget_busy",
    "router",
    "settings",
]
