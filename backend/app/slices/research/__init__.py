"""Public front door for the research vertical slice."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .models import (
    ApiUsageLog,
    BrandScrape,
    BrandScrapedAd,
    FacebookPage,
    KeywordBlacklist,
    PageBlacklist,
    SavedSearch,
    ScrapedAd,
    SearchLog,
    Vertical,
    generate_uuid,
    new_id,
)
from .schemas import (
    AdSearchRequest,
    BrandScrapeCreate,
    BrandScrapeListResponse,
    BrandScrapeResponse,
    BrandScrapedAdResponse,
    SavedSearchBase,
    SavedSearchResponse,
    ScrapedAdBase,
    ScrapedAdCreate,
    ScrapedAdResponse,
    ScrapedAdSearchResult,
)

if TYPE_CHECKING:
    from fastapi import APIRouter

    research_router: APIRouter

__all__ = [
    "AdSearchRequest",
    "ApiUsageLog",
    "BrandScrape",
    "BrandScrapeCreate",
    "BrandScrapeListResponse",
    "BrandScrapeResponse",
    "BrandScrapedAd",
    "BrandScrapedAdResponse",
    "FacebookPage",
    "KeywordBlacklist",
    "PageBlacklist",
    "SavedSearch",
    "SavedSearchBase",
    "SavedSearchResponse",
    "ScrapedAd",
    "ScrapedAdBase",
    "ScrapedAdCreate",
    "ScrapedAdResponse",
    "ScrapedAdSearchResult",
    "SearchLog",
    "Vertical",
    "generate_uuid",
    "new_id",
    "research_router",
    "run_scheduled_searches",
]


def __getattr__(name: str) -> Any:
    if name == "research_router":
        from .router import router

        return router
    if name == "run_scheduled_searches":
        from .service import run_scheduled_searches

        return run_scheduled_searches
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
