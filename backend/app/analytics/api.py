# @moved-to backend/app/slices/analytics/routes_analytics.py
"""Compatibility shim forwarding legacy analytics routes to app.slices.analytics."""

from app.core.config import settings
from app.slices.analytics import (
    account_owned,
    analytics_now as now,
    analytics_router as router,
    configured,
    pattern_options,
    scope,
    source_owned,
)
from app.slices.delivery import DeliveryRoute, page, problem

__all__ = [
    "DeliveryRoute",
    "account_owned",
    "configured",
    "now",
    "page",
    "pattern_options",
    "problem",
    "router",
    "scope",
    "settings",
    "source_owned",
]
