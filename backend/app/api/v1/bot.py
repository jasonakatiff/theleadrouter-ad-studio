# @moved-to backend/app/slices/analytics/routes_overview.py
"""Compatibility shim forwarding legacy bot routes to app.slices.analytics."""

from app.slices.analytics import bot_router as router, build_overview

__all__ = ["build_overview", "router"]
