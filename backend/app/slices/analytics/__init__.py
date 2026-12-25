"""Public front door for the analytics vertical slice."""

from __future__ import annotations

from typing import Any

from .models import (
    AnalyticsAccount,
    AnalyticsAd,
    AnalyticsAudit,
    AnalyticsInsight,
    AnalyticsSettings,
    AnalyticsSource,
    AnalyticsStagedRow,
    generate_uuid,
    new_id,
)

__all__ = [
    "AnalyticsAccount",
    "AnalyticsAd",
    "AnalyticsAudit",
    "AnalyticsInsight",
    "AnalyticsSettings",
    "AnalyticsSource",
    "AnalyticsStagedRow",
    "_fetch_google_rows",
    "_fetch_meta_rows",
    "_fetch_tiktok_rows",
    "_normalize",
    "account_owned",
    "analytics_now",
    "analytics_router",
    "bot_router",
    "build_overview",
    "collect_workspace_observations",
    "configured",
    "dashboard_router",
    "generate_uuid",
    "get_dashboard_stats",
    "new_id",
    "overview_module",
    "overview_router",
    "pattern_options",
    "record_analytics_audit",
    "scope",
    "source_owned",
]

_SERVICE_ATTRS = {
    "analytics_now",
    "collect_workspace_observations",
    "record_analytics_audit",
}
_ANALYTICS_ROUTE_ATTRS = {
    "account_owned",
    "analytics_router",
    "configured",
    "pattern_options",
    "scope",
    "source_owned",
}
_OVERVIEW_ROUTE_ATTRS = {
    "_fetch_google_rows",
    "_fetch_meta_rows",
    "_fetch_tiktok_rows",
    "_normalize",
    "bot_router",
    "build_overview",
    "dashboard_router",
    "get_dashboard_stats",
    "overview_router",
}


def __getattr__(name: str) -> Any:
    if name in _SERVICE_ATTRS:
        from . import service as mod
    elif name in _ANALYTICS_ROUTE_ATTRS:
        from . import routes_analytics as mod
    elif name in _OVERVIEW_ROUTE_ATTRS:
        from . import routes_overview as mod
    elif name == "overview_module":
        from . import routes_overview as mod

        globals()[name] = mod
        return mod
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(mod, name)
    globals()[name] = value
    return value
