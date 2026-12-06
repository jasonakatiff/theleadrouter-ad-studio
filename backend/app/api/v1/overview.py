# @moved-to backend/app/slices/analytics/routes_overview.py
"""Compatibility shim forwarding legacy overview routes to app.slices.analytics."""

from app.slices.analytics import (
    _fetch_google_rows,
    _fetch_meta_rows,
    _fetch_tiktok_rows,
    _normalize,
    build_overview,
    overview_router as router,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "_fetch_google_rows",
    "_fetch_meta_rows",
    "_fetch_tiktok_rows",
    "_normalize",
    "build_overview",
    "capture_exception",
    "router",
]
