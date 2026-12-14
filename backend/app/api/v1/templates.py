# @moved-to backend/app/slices/creative_studio/routes_studio.py
"""Compatibility shim forwarding legacy template routes to app.slices.creative_studio."""

from app.slices.creative_studio import UPLOAD_DIR, templates_router as router

__all__ = ["UPLOAD_DIR", "router"]
