"""Workspace-scoped search execution, rate limiting, and saved-search domain service."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services.scraper import FacebookAdsLibraryAPI
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import observe

from .directory_service import (
    add_keyword_blacklist,
    add_page_blacklist,
    create_brand_scrape,
    create_vertical,
    delete_brand_scrape,
    get_brand_scrape,
    get_vertical_aggregated_ads,
    get_vertical_page_ads,
    list_brand_scrapes,
    list_facebook_pages,
    list_keyword_blacklist,
    list_page_blacklist,
    list_verticals,
    remove_keyword_blacklist,
    remove_page_blacklist,
)
from .models import (
    ApiUsageLog,
    FacebookPage,
    KeywordBlacklist,
    PageBlacklist,
    SavedSearch,
    ScrapedAd,
    SearchLog,
)
from .schemas import AdSearchRequest


def compute_content_hash(ad_data: Any) -> str:
    content = (
        f"{ad_data.brand_name or ''}|{ad_data.headline or ''}|"
        f"{ad_data.ad_copy or ''}|{ad_data.cta_text or ''}"
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def check_workspace_rate_limit(
    db: Session,
    workspace_id: str,
    max_calls: int = 200,
    window_minutes: int = 59,
) -> tuple[bool, int, int]:
    ws_id = require_workspace_id(workspace_id)
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(minutes=window_minutes)
    total_calls = (
        with_workspace(
            db.query(func.sum(SearchLog.api_calls_made)), ws_id, SearchLog
        )
        .filter(SearchLog.created_at >= window_start)
        .scalar()
        or 0
    )
    remaining = max(0, max_calls - int(total_calls))
    reset_seconds = 0
    if total_calls >= max_calls:
        oldest = (
            with_workspace(db.query(SearchLog), ws_id, SearchLog)
            .filter(SearchLog.created_at >= window_start)
            .order_by(SearchLog.created_at.asc())
            .first()
        )
        if oldest and oldest.created_at:
            created = oldest.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            reset_time = created + timedelta(minutes=window_minutes)
            reset_seconds = max(0, int((reset_time - now).total_seconds()))
    return int(total_calls) < max_calls, remaining, reset_seconds


def get_workspace_rate_limit_stats(
    db: Session,
    workspace_id: str,
    max_calls: int = 200,
    window_minutes: int = 59,
) -> dict[str, int]:
    ws_id = require_workspace_id(workspace_id)
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(minutes=window_minutes)
    total_calls = (
        with_workspace(
            db.query(func.sum(SearchLog.api_calls_made)), ws_id, SearchLog
        )
        .filter(SearchLog.created_at >= window_start)
        .scalar()
        or 0
    )
    remaining = max(0, max_calls - int(total_calls))
    reset_seconds = 0
    if total_calls > 0:
        oldest = (
            with_workspace(db.query(SearchLog), ws_id, SearchLog)
            .filter(SearchLog.created_at >= window_start)
            .order_by(SearchLog.created_at.asc())
            .first()
        )
        if oldest and oldest.created_at:
            created = oldest.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            reset_time = created + timedelta(minutes=window_minutes)
            reset_seconds = max(0, int((reset_time - now).total_seconds()))
    return {
        "limit": max_calls,
        "used": int(total_calls),
        "remaining": remaining,
        "reset_in_seconds": reset_seconds,
        "window_minutes": window_minutes,
    }


def _filter_ads_for_workspace(
    db: Session,
    workspace_id: str,
    ads: list[Any],
) -> list[Any]:
    ws_id = require_workspace_id(workspace_id)
    blocked_pages = {
        row.page_name.lower()
        for row in with_workspace(db.query(PageBlacklist), ws_id, PageBlacklist).all()
    }
    blocked_keywords = [
        row.keyword.lower()
        for row in with_workspace(
            db.query(KeywordBlacklist), ws_id, KeywordBlacklist
        ).all()
    ]
    if not blocked_pages and not blocked_keywords:
        return list(ads)

    filtered = []
    for ad in ads:
        brand_lower = (ad.brand_name or "").lower()
        if brand_lower and brand_lower in blocked_pages:
            continue
        haystack = " ".join(
            [
                brand_lower,
                (ad.headline or "").lower(),
                (ad.ad_copy or "").lower(),
                (ad.cta_text or "").lower(),
            ]
        )
        if any(kw in haystack for kw in blocked_keywords):
            continue
        filtered.append(ad)
    return filtered


async def search_ads_without_saving(
    db: Session,
    workspace_id: str,
    request: AdSearchRequest,
) -> list[Any]:
    ws_id = require_workspace_id(workspace_id)
    scraper = FacebookAdsLibraryAPI(db=None)
    raw_ads = await scraper.search_ads(
        request.query,
        request.limit,
        request.country,
        request.offset,
        request.exclude_ids,
        request.negative_keywords,
    )
    return _filter_ads_for_workspace(db, ws_id, raw_ads)


@observe("research.search_and_save")
async def search_and_save(
    db: Session,
    workspace_id: str,
    request: AdSearchRequest,
) -> tuple[SavedSearch, list[ScrapedAd]]:
    ws_id = require_workspace_id(workspace_id)
    scraper = FacebookAdsLibraryAPI(db=None)
    raw_ads = await scraper.search_ads(
        request.query,
        request.limit,
        request.country,
        request.offset,
        request.exclude_ids,
        request.negative_keywords,
    )
    ads = _filter_ads_for_workspace(db, ws_id, raw_ads)

    api_calls_est = max(1, (request.limit + 299) // 300) if raw_ads else 0
    db.add(
        ApiUsageLog(
            workspace_id=ws_id,
            endpoint="facebook_ads_library",
            api_calls=api_calls_est,
            ads_returned=len(raw_ads),
            ads_saved=len(ads),
            query=request.query,
            date=str(date.today()),
        )
    )

    saved_search = SavedSearch(
        workspace_id=ws_id,
        query=request.query,
        country=request.country,
        negative_keywords=request.negative_keywords or None,
        vertical_id=request.vertical_id,
        search_type=request.search_type,
        schedule_config=request.schedule_config,
        is_active=True if request.search_type != "one_time" else None,
        ads_requested=request.limit,
        ads_returned=len(ads),
    )
    db.add(saved_search)
    db.flush()

    saved_ads: list[ScrapedAd] = []
    seen_hashes: set[str] = set()
    ads_new = 0
    ads_duplicate = 0

    all_hashes = [compute_content_hash(ad) for ad in ads if compute_content_hash(ad)]
    existing_by_hash: dict[str, ScrapedAd] = {}
    if all_hashes:
        existing_rows = (
            with_workspace(db.query(ScrapedAd), ws_id, ScrapedAd)
            .filter(ScrapedAd.content_hash.in_(all_hashes))
            .all()
        )
        existing_by_hash = {
            row.content_hash: row for row in existing_rows if row.content_hash
        }

    for ad_data in ads:
        content_hash = compute_content_hash(ad_data)
        if content_hash and content_hash in seen_hashes:
            ads_duplicate += 1
            continue
        if content_hash:
            seen_hashes.add(content_hash)

        existing = existing_by_hash.get(content_hash) if content_hash else None
        if existing is None and ad_data.external_id:
            existing = (
                with_workspace(db.query(ScrapedAd), ws_id, ScrapedAd)
                .filter(ScrapedAd.external_id == ad_data.external_id)
                .first()
            )

        if existing is not None:
            existing.last_seen = datetime.now(timezone.utc)
            existing.seen_count = (existing.seen_count or 0) + 1
            saved_ads.append(existing)
            ads_duplicate += 1
            continue

        ads_new += 1
        fb_page: Optional[FacebookPage] = None
        if ad_data.brand_name:
            fb_page = (
                with_workspace(db.query(FacebookPage), ws_id, FacebookPage)
                .filter(FacebookPage.page_name == ad_data.brand_name)
                .first()
            )
            if fb_page is None:
                fb_page = FacebookPage(
                    workspace_id=ws_id,
                    page_name=ad_data.brand_name,
                    total_ads=0,
                )
                db.add(fb_page)
                db.flush()

        ad_dict = (
            ad_data.model_dump()
            if hasattr(ad_data, "model_dump")
            else ad_data.dict()
        )
        ad_dict["content_hash"] = content_hash
        if fb_page is not None:
            ad_dict["facebook_page_id"] = fb_page.id

        db_ad = ScrapedAd(
            workspace_id=ws_id,
            search_id=saved_search.id,
            **ad_dict,
        )
        db.add(db_ad)
        saved_ads.append(db_ad)
        if content_hash:
            existing_by_hash[content_hash] = db_ad

    db.flush()

    page_ids = {ad.facebook_page_id for ad in saved_ads if ad.facebook_page_id}
    for page_id in page_ids:
        total = (
            with_workspace(db.query(func.count(ScrapedAd.id)), ws_id, ScrapedAd)
            .filter(ScrapedAd.facebook_page_id == page_id)
            .scalar()
        )
        fb_page = (
            with_workspace(db.query(FacebookPage), ws_id, FacebookPage)
            .filter(FacebookPage.id == page_id)
            .first()
        )
        if fb_page is not None:
            fb_page.total_ads = total

    saved_search.ads_new = ads_new
    saved_search.ads_duplicate = ads_duplicate
    db.commit()
    db.refresh(saved_search)
    return saved_search, saved_ads


def list_saved_searches(db: Session, workspace_id: str) -> list[SavedSearch]:
    ws_id = require_workspace_id(workspace_id)
    return (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .order_by(SavedSearch.created_at.desc())
        .all()
    )


def get_saved_search(
    db: Session,
    workspace_id: str,
    search_id: str,
) -> Optional[SavedSearch]:
    ws_id = require_workspace_id(workspace_id)
    return (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .filter(SavedSearch.id == search_id)
        .first()
    )


def delete_saved_search(db: Session, workspace_id: str, search_id: str) -> bool:
    ws_id = require_workspace_id(workspace_id)
    search = (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .filter(SavedSearch.id == search_id)
        .first()
    )
    if search is None:
        return False
    db.delete(search)
    db.commit()
    return True


def list_api_usage(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    rows = (
        with_workspace(
            db.query(
                ApiUsageLog.date,
                func.sum(ApiUsageLog.api_calls).label("total_calls"),
                func.sum(ApiUsageLog.ads_returned).label("total_returned"),
                func.sum(ApiUsageLog.ads_saved).label("total_saved"),
                func.count(ApiUsageLog.id).label("search_count"),
            ),
            ws_id,
            ApiUsageLog,
        )
        .group_by(ApiUsageLog.date)
        .order_by(ApiUsageLog.date.desc())
        .all()
    )
    return [
        {
            "date": row.date,
            "total_calls": row.total_calls,
            "total_returned": row.total_returned,
            "total_saved": row.total_saved,
            "search_count": row.search_count,
        }
        for row in rows
    ]


async def run_scheduled_searches(
    db: Session,
    workspace_id: str,
) -> dict[str, str]:
    ws_id = require_workspace_id(workspace_id)
    now = datetime.now(timezone.utc)
    scheduled = (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .filter(
            SavedSearch.search_type.in_(["scheduled_daily", "scheduled_weekly"]),
            SavedSearch.is_active.is_(True),
        )
        .all()
    )
    for item in scheduled:
        last_run = item.last_run
        if last_run is not None and last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
        is_due = (
            last_run is None
            or (
                item.search_type == "scheduled_daily"
                and now - last_run >= timedelta(hours=24)
            )
            or (
                item.search_type == "scheduled_weekly"
                and now - last_run >= timedelta(days=7)
            )
        )
        if not is_due:
            continue
        req = AdSearchRequest(
            query=item.query,
            country=item.country or "US",
            negative_keywords=item.negative_keywords or [],
            vertical_id=item.vertical_id,
            limit=100,
            search_type=item.search_type,
        )
        await search_and_save(db, ws_id, req)
        item.last_run = now
        db.commit()
    return {"message": "Scheduled searches completed"}


__all__ = [
    "add_keyword_blacklist",
    "add_page_blacklist",
    "check_workspace_rate_limit",
    "compute_content_hash",
    "create_brand_scrape",
    "create_vertical",
    "delete_brand_scrape",
    "delete_saved_search",
    "get_brand_scrape",
    "get_saved_search",
    "get_vertical_aggregated_ads",
    "get_vertical_page_ads",
    "get_workspace_rate_limit_stats",
    "list_api_usage",
    "list_brand_scrapes",
    "list_facebook_pages",
    "list_keyword_blacklist",
    "list_page_blacklist",
    "list_saved_searches",
    "list_verticals",
    "remove_keyword_blacklist",
    "remove_page_blacklist",
    "run_scheduled_searches",
    "search_ads_without_saving",
    "search_and_save",
]
