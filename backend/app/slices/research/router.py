"""FastAPI router for workspace-scoped ad research endpoints."""

from __future__ import annotations

import sys
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from app.core.deps import require_permission, require_role
from app.core.rate_limit import limiter as slowapi_limiter
from app.services.rate_limiter import rate_limiter as default_rate_limiter
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.telemetry.runtime import capture_exception

from . import service
from .schemas import (
    AdSearchRequest,
    BrandScrapeCreate,
    BrandScrapeListResponse,
    BrandScrapeResponse,
    SavedSearchResponse,
    ScrapedAdSearchResult,
)

router = APIRouter()


def _resolve_rate_limiter():
    shim = sys.modules.get("app.api.v1.research")
    if shim is not None and hasattr(shim, "rate_limiter"):
        return getattr(shim, "rate_limiter")
    return default_rate_limiter


@router.post("/search", response_model=List[ScrapedAdSearchResult])
@slowapi_limiter.limit("30/minute")
async def search_ads(
    request: Request,
    payload: AdSearchRequest,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    limiter = _resolve_rate_limiter()
    if limiter is not default_rate_limiter:
        allowed, _remaining, reset_seconds = limiter.check_limit(ctx.db)
    else:
        allowed, _remaining, reset_seconds = service.check_workspace_rate_limit(
            ctx.db, ctx.workspace_id
        )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Try again in {reset_seconds} seconds.",
        )
    return await service.search_ads_without_saving(ctx.db, ctx.workspace_id, payload)


@router.post("/search-and-save")
@slowapi_limiter.limit("30/minute")
async def search_and_save_route(
    request: Request,
    payload: AdSearchRequest,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    limiter = _resolve_rate_limiter()
    if limiter is not default_rate_limiter:
        allowed, _remaining, reset_seconds = limiter.check_limit(ctx.db)
    else:
        allowed, _remaining, reset_seconds = service.check_workspace_rate_limit(
            ctx.db, ctx.workspace_id
        )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Try again in {reset_seconds} seconds.",
        )

    saved_search, ads = await service.search_and_save(
        ctx.db, ctx.workspace_id, payload
    )
    return {
        "search_id": saved_search.id,
        "query": saved_search.query,
        "country": saved_search.country,
        "ads_count": len(ads),
    }


@router.get("/saved-searches", response_model=List[SavedSearchResponse])
def get_saved_searches(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_saved_searches(ctx.db, ctx.workspace_id)


@router.get("/saved-searches/{search_id}", response_model=SavedSearchResponse)
def get_saved_search(
    search_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    search = service.get_saved_search(ctx.db, ctx.workspace_id, search_id)
    if search is None:
        raise HTTPException(status_code=404, detail="Search not found")
    return search


@router.delete("/saved-searches/{search_id}")
def delete_saved_search(
    search_id: str,
    _current_user: User = Depends(require_permission("ads:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    if service.delete_saved_search(ctx.db, ctx.workspace_id, search_id):
        return {"message": "Search deleted"}
    raise HTTPException(status_code=404, detail="Search not found")


@router.get("/api-usage")
def get_api_usage(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_api_usage(ctx.db, ctx.workspace_id)


@router.get("/blacklist")
def get_blacklist(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_page_blacklist(ctx.db, ctx.workspace_id)


@router.post("/blacklist")
def add_to_blacklist(
    page_name: str,
    reason: Optional[str] = None,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.add_page_blacklist(ctx.db, ctx.workspace_id, page_name, reason)


@router.delete("/blacklist/{blacklist_id}")
def remove_from_blacklist(
    blacklist_id: str,
    _current_user: User = Depends(require_permission("ads:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.remove_page_blacklist(ctx.db, ctx.workspace_id, blacklist_id)


@router.get("/keyword-blacklist")
def get_keyword_blacklist(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_keyword_blacklist(ctx.db, ctx.workspace_id)


@router.post("/keyword-blacklist")
def add_to_keyword_blacklist(
    keyword: str,
    reason: Optional[str] = None,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.add_keyword_blacklist(ctx.db, ctx.workspace_id, keyword, reason)


@router.delete("/keyword-blacklist/{blacklist_id}")
def remove_from_keyword_blacklist(
    blacklist_id: str,
    _current_user: User = Depends(require_permission("ads:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.remove_keyword_blacklist(ctx.db, ctx.workspace_id, blacklist_id)


@router.get("/rate-limit")
def get_rate_limit(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    limiter = _resolve_rate_limiter()
    if limiter is not default_rate_limiter:
        return limiter.get_usage_stats(ctx.db)
    return service.get_workspace_rate_limit_stats(ctx.db, ctx.workspace_id)


@router.get("/facebook-pages")
def get_facebook_pages(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    sort_by: str = "total_ads",
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_facebook_pages(
        ctx.db,
        ctx.workspace_id,
        limit=limit,
        offset=offset,
        sort_by=sort_by,
    )


@router.get("/verticals")
def get_verticals(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_verticals(ctx.db, ctx.workspace_id)


@router.post("/run-scheduled-searches")
@slowapi_limiter.limit("5/minute")
async def run_scheduled_searches(
    request: Request,
    _current_user: User = Depends(require_role("admin")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return await service.run_scheduled_searches(ctx.db, ctx.workspace_id)


@router.post("/verticals")
def create_vertical(
    name: str,
    description: Optional[str] = None,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.create_vertical(ctx.db, ctx.workspace_id, name, description)


@router.get("/verticals/{vertical_id}/aggregated-ads")
def get_vertical_aggregated_ads(
    vertical_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    try:
        return service.get_vertical_aggregated_ads(
            ctx.db, ctx.workspace_id, vertical_id
        )
    except HTTPException:
        raise
    except Exception as exc:
        capture_exception(exc, "research.get_vertical_aggregated_ads")
        raise HTTPException(
            status_code=500, detail="Error fetching aggregated ads"
        ) from exc


@router.get("/verticals/{vertical_id}/pages/{page_id}/ads")
def get_vertical_page_ads(
    vertical_id: str,
    page_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    try:
        return service.get_vertical_page_ads(
            ctx.db, ctx.workspace_id, vertical_id, page_id
        )
    except HTTPException:
        raise
    except Exception as exc:
        capture_exception(exc, "research.get_vertical_page_ads")
        raise HTTPException(
            status_code=500, detail="Error fetching page ads"
        ) from exc


@router.post("/brand-scrapes", response_model=BrandScrapeListResponse)
@slowapi_limiter.limit("10/minute")
async def create_brand_scrape(
    request: Request,
    payload: BrandScrapeCreate,
    background_tasks: BackgroundTasks,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return await service.create_brand_scrape(
        ctx.db, ctx.workspace_id, payload, background_tasks
    )


@router.get("/brand-scrapes", response_model=List[BrandScrapeListResponse])
def get_brand_scrapes(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_brand_scrapes(ctx.db, ctx.workspace_id)


@router.get("/brand-scrapes/{scrape_id}", response_model=BrandScrapeResponse)
def get_brand_scrape(
    scrape_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.get_brand_scrape(ctx.db, ctx.workspace_id, scrape_id)


@router.delete("/brand-scrapes/{scrape_id}")
async def delete_brand_scrape(
    scrape_id: str,
    _current_user: User = Depends(require_permission("ads:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return await service.delete_brand_scrape(ctx.db, ctx.workspace_id, scrape_id)
