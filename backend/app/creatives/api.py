# @moved-to backend/app/slices/creative_studio/routes_creatives.py
"""Compatibility shim forwarding legacy creative library routes to app.slices.creative_studio."""

from app.creatives.analysis import analyze_media
from app.slices.creative_studio import (
    MEDIA_TYPES,
    asset_json,
    creatives_router as router,
    get_asset,
    store_upload,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "MEDIA_TYPES",
    "analyze_media",
    "asset_json",
    "capture_exception",
    "get_asset",
    "router",
    "store_upload",
]
