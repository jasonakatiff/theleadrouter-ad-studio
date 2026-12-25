# @moved-to backend/app/slices/creative_studio/routes_studio.py
"""Compatibility shim forwarding legacy ad-style routes to app.slices.creative_studio."""

from app.slices.creative_studio import (
    AdStyleCreate,
    AdStyleResponse,
    AdStyleUpdate,
    ad_styles_router as router,
)

__all__ = ["AdStyleCreate", "AdStyleResponse", "AdStyleUpdate", "router"]
