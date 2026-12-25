# @moved-to backend/app/slices/creative_studio/routes_studio.py
"""Compatibility shim forwarding legacy ad-remix routes to app.slices.creative_studio."""

from app.services.ad_remix_service import deconstruct_template, reconstruct_ad
from app.slices.creative_studio import ad_remix_router as router
from app.telemetry.runtime import capture_exception

__all__ = ["capture_exception", "deconstruct_template", "reconstruct_ad", "router"]
