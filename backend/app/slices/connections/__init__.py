"""Public front door for the connections vertical slice."""

from __future__ import annotations

import importlib
from typing import Any

from .models import (
    AccountSnapshot,
    AccountSyncJob,
    GoogleAdsConnection,
    LeadRouterConnection,
    LeadRouterDefault,
    MetaAdsConnection,
    ProviderConnection,
    TikTokAdsConnection,
    generate_uuid,
    new_id,
)

__all__ = [
    "AccountSnapshot",
    "AccountSyncJob",
    "GoogleAdsConnection",
    "LeadRouterConnection",
    "LeadRouterDefault",
    "MetaAdsConnection",
    "ProviderConnection",
    "TikTokAdsConnection",
    "generate_uuid",
    "google_ads_api_router",
    "google_ads_module",
    "leadrouter_api_router",
    "leadrouter_module",
    "new_id",
    "tiktok_ads_api_router",
    "tiktok_ads_module",
    "verify_connection_exists",
]


def __getattr__(name: str) -> Any:
    if name == "verify_connection_exists":
        svc = importlib.import_module(".service", __name__)
        globals()["verify_connection_exists"] = svc.verify_connection_exists
        return svc.verify_connection_exists
    if name in {"google_ads_module", "google_ads_api_router"}:
        mod = importlib.import_module(".google_ads_router", __name__)
        globals()["google_ads_module"] = mod
        globals()["google_ads_api_router"] = mod.router
        return globals()[name]
    if name in {"tiktok_ads_module", "tiktok_ads_api_router"}:
        mod = importlib.import_module(".tiktok_ads_router", __name__)
        globals()["tiktok_ads_module"] = mod
        globals()["tiktok_ads_api_router"] = mod.router
        return globals()[name]
    if name in {"leadrouter_module", "leadrouter_api_router"}:
        mod = importlib.import_module(".leadrouter_router", __name__)
        globals()["leadrouter_module"] = mod
        globals()["leadrouter_api_router"] = mod.router
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
