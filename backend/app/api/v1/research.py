# @moved-to backend/app/slices/research/router.py
"""Forwarding shim for research endpoints and test-imported symbols."""

from app.services.brand_scraper import (
    BrandScraperService,
    parse_page_id_from_url,
    parse_search_query_from_url,
)
from app.services.rate_limiter import rate_limiter
from app.services.research_service import ResearchService
from app.services.scheduler_service import SchedulerService
from app.slices.research import (
    AdSearchRequest,
    BrandScrapeCreate,
    BrandScrapeListResponse,
    BrandScrapeResponse,
    SavedSearchResponse,
    ScrapedAdCreate,
    ScrapedAdResponse,
    ScrapedAdSearchResult,
    research_router as router,
)

__all__ = [
    "AdSearchRequest",
    "BrandScrapeCreate",
    "BrandScrapeListResponse",
    "BrandScrapeResponse",
    "BrandScraperService",
    "ResearchService",
    "SavedSearchResponse",
    "SchedulerService",
    "ScrapedAdCreate",
    "ScrapedAdResponse",
    "ScrapedAdSearchResult",
    "parse_page_id_from_url",
    "parse_search_query_from_url",
    "rate_limiter",
    "router",
]
