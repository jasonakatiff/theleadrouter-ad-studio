# @moved-to backend/app/slices/analytics/routes_overview.py
"""Compatibility shim forwarding legacy dashboard stats routes to app.slices.analytics."""

from app.slices.analytics import dashboard_router as router, get_dashboard_stats

__all__ = ["get_dashboard_stats", "router"]
