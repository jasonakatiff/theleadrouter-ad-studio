"""Workspace-scoped directory, blacklist, vertical, and brand-scrape operations."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import case, desc, distinct, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.services.brand_scraper import (
    BrandScraperService,
    parse_page_id_from_url,
    parse_search_query_from_url,
)
from app.slices.rls import activate_workspace_rls
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception

from .models import (
    BrandScrape,
    FacebookPage,
    KeywordBlacklist,
    PageBlacklist,
    SavedSearch,
    ScrapedAd,
    Vertical,
)
from .schemas import BrandScrapeCreate


def list_page_blacklist(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    pages = (
        with_workspace(db.query(PageBlacklist), ws_id, PageBlacklist)
        .order_by(PageBlacklist.created_at.desc())
        .all()
    )
    return [
        {
            "id": p.id,
            "page_name": p.page_name,
            "reason": p.reason,
            "created_at": p.created_at.isoformat(),
        }
        for p in pages
    ]


def add_page_blacklist(
    db: Session,
    workspace_id: str,
    page_name: str,
    reason: Optional[str] = None,
) -> dict[str, Any]:
    ws_id = require_workspace_id(workspace_id)
    existing = (
        with_workspace(db.query(PageBlacklist), ws_id, PageBlacklist)
        .filter(PageBlacklist.page_name == page_name)
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=400, detail="Page already blacklisted")

    entry = PageBlacklist(workspace_id=ws_id, page_name=page_name, reason=reason)
    db.add(entry)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail="Page already blacklisted") from exc
    db.refresh(entry)
    return {
        "id": entry.id,
        "page_name": entry.page_name,
        "reason": entry.reason,
        "created_at": entry.created_at.isoformat(),
    }


def remove_page_blacklist(
    db: Session,
    workspace_id: str,
    blacklist_id: str,
) -> dict[str, str]:
    ws_id = require_workspace_id(workspace_id)
    entry = (
        with_workspace(db.query(PageBlacklist), ws_id, PageBlacklist)
        .filter(PageBlacklist.id == blacklist_id)
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Blacklist entry not found")
    db.delete(entry)
    db.commit()
    return {"message": "Removed from blacklist"}


def list_keyword_blacklist(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    keywords = (
        with_workspace(db.query(KeywordBlacklist), ws_id, KeywordBlacklist)
        .order_by(KeywordBlacklist.created_at.desc())
        .all()
    )
    return [
        {
            "id": k.id,
            "keyword": k.keyword,
            "reason": k.reason,
            "created_at": k.created_at.isoformat(),
        }
        for k in keywords
    ]


def add_keyword_blacklist(
    db: Session,
    workspace_id: str,
    keyword: str,
    reason: Optional[str] = None,
) -> dict[str, Any]:
    ws_id = require_workspace_id(workspace_id)
    normalized = keyword.lower()
    existing = (
        with_workspace(db.query(KeywordBlacklist), ws_id, KeywordBlacklist)
        .filter(KeywordBlacklist.keyword == normalized)
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=400, detail="Keyword already blacklisted")

    entry = KeywordBlacklist(workspace_id=ws_id, keyword=normalized, reason=reason)
    db.add(entry)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400, detail="Keyword already blacklisted"
        ) from exc
    db.refresh(entry)
    return {
        "id": entry.id,
        "keyword": entry.keyword,
        "reason": entry.reason,
        "created_at": entry.created_at.isoformat(),
    }


def remove_keyword_blacklist(
    db: Session,
    workspace_id: str,
    blacklist_id: str,
) -> dict[str, str]:
    ws_id = require_workspace_id(workspace_id)
    entry = (
        with_workspace(db.query(KeywordBlacklist), ws_id, KeywordBlacklist)
        .filter(KeywordBlacklist.id == blacklist_id)
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Keyword blacklist entry not found")
    db.delete(entry)
    db.commit()
    return {"message": "Removed from keyword blacklist"}


def list_facebook_pages(
    db: Session,
    workspace_id: str,
    limit: int = 50,
    offset: int = 0,
    sort_by: str = "total_ads",
) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    blacklisted_names = {
        p.page_name.lower()
        for p in with_workspace(
            db.query(PageBlacklist.page_name), ws_id, PageBlacklist
        ).all()
    }

    query = with_workspace(db.query(FacebookPage), ws_id, FacebookPage)
    if sort_by == "total_ads":
        query = query.order_by(desc(FacebookPage.total_ads))
    elif sort_by == "page_name":
        query = query.order_by(FacebookPage.page_name)
    elif sort_by == "last_seen":
        query = query.order_by(desc(FacebookPage.last_seen))

    pages = [
        p
        for p in query.offset(offset).limit(limit).all()
        if p.page_name.lower() not in blacklisted_names
    ]
    vertical_map = {
        v.id: v.name
        for v in with_workspace(db.query(Vertical), ws_id, Vertical).all()
    }
    return [
        {
            "id": p.id,
            "page_name": p.page_name,
            "page_url": p.page_url,
            "total_ads": p.total_ads,
            "vertical_id": p.vertical_id,
            "vertical_name": vertical_map.get(p.vertical_id) if p.vertical_id else None,
            "first_seen": p.first_seen.isoformat() if p.first_seen else None,
            "last_seen": p.last_seen.isoformat() if p.last_seen else None,
        }
        for p in pages
    ]


def list_verticals(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    verticals = (
        with_workspace(db.query(Vertical), ws_id, Vertical)
        .order_by(Vertical.name)
        .all()
    )
    return [
        {
            "id": v.id,
            "name": v.name,
            "description": v.description,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        }
        for v in verticals
    ]


def create_vertical(
    db: Session,
    workspace_id: str,
    name: str,
    description: Optional[str] = None,
) -> dict[str, Any]:
    ws_id = require_workspace_id(workspace_id)
    existing = (
        with_workspace(db.query(Vertical), ws_id, Vertical)
        .filter(Vertical.name == name)
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=400, detail="Vertical already exists")

    vertical = Vertical(workspace_id=ws_id, name=name, description=description)
    db.add(vertical)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail="Vertical already exists") from exc
    db.refresh(vertical)
    return {
        "id": vertical.id,
        "name": vertical.name,
        "description": vertical.description,
        "created_at": vertical.created_at.isoformat() if vertical.created_at else None,
    }


def get_vertical_aggregated_ads(
    db: Session,
    workspace_id: str,
    vertical_id: str,
) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    searches = (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .filter(SavedSearch.vertical_id == vertical_id)
        .all()
    )
    search_ids = [s.id for s in searches]
    if not search_ids:
        return []

    blacklisted_names = {
        p.page_name.lower()
        for p in with_workspace(
            db.query(PageBlacklist.page_name), ws_id, PageBlacklist
        ).all()
    }
    unique_key = func.coalesce(ScrapedAd.content_hash, ScrapedAd.id)
    ads_by_page = (
        with_workspace(
            db.query(
                FacebookPage.page_name,
                FacebookPage.id.label("page_id"),
                func.count(distinct(unique_key)).label("total_ads"),
                func.sum(case((ScrapedAd.media_type == "image", 1), else_=0)).label(
                    "image_count"
                ),
                func.sum(case((ScrapedAd.media_type == "video", 1), else_=0)).label(
                    "video_count"
                ),
                func.sum(case((ScrapedAd.media_type == "carousel", 1), else_=0)).label(
                    "carousel_count"
                ),
            ).join(ScrapedAd, ScrapedAd.facebook_page_id == FacebookPage.id),
            ws_id,
            FacebookPage,
            ScrapedAd,
        )
        .filter(ScrapedAd.search_id.in_(search_ids))
        .group_by(FacebookPage.id, FacebookPage.page_name)
        .order_by(func.count(distinct(unique_key)).desc())
        .all()
    )
    return [
        {
            "page_name": row.page_name,
            "page_id": row.page_id,
            "total_ads": row.total_ads,
            "image_count": row.image_count or 0,
            "video_count": row.video_count or 0,
            "carousel_count": row.carousel_count or 0,
        }
        for row in ads_by_page
        if row.page_name.lower() not in blacklisted_names
    ]


def get_vertical_page_ads(
    db: Session,
    workspace_id: str,
    vertical_id: str,
    page_id: str,
) -> list[dict[str, Any]]:
    ws_id = require_workspace_id(workspace_id)
    searches = (
        with_workspace(db.query(SavedSearch), ws_id, SavedSearch)
        .filter(SavedSearch.vertical_id == vertical_id)
        .all()
    )
    search_ids = [s.id for s in searches]
    if not search_ids:
        return []

    unique_key = func.coalesce(ScrapedAd.content_hash, ScrapedAd.id)
    subq = (
        with_workspace(
            db.query(
                unique_key.label("unique_key"),
                func.min(ScrapedAd.id).label("min_id"),
            ),
            ws_id,
            ScrapedAd,
        )
        .filter(
            ScrapedAd.facebook_page_id == page_id,
            ScrapedAd.search_id.in_(search_ids),
        )
        .group_by(unique_key)
        .subquery()
    )
    ads = (
        with_workspace(db.query(ScrapedAd), ws_id, ScrapedAd)
        .join(subq, ScrapedAd.id == subq.c.min_id)
        .order_by(ScrapedAd.created_at.desc())
        .all()
    )
    return [
        {
            "id": ad.id,
            "brand_name": ad.brand_name,
            "headline": ad.headline,
            "ad_copy": ad.ad_copy,
            "cta_text": ad.cta_text,
            "media_type": ad.media_type,
            "ad_link": ad.ad_link,
            "start_date": ad.start_date,
            "platforms": ad.platforms,
            "seen_count": ad.seen_count or 1,
            "first_seen": ad.first_seen.isoformat() if ad.first_seen else None,
            "last_seen": ad.last_seen.isoformat() if ad.last_seen else None,
        }
        for ad in ads
    ]


async def create_brand_scrape(
    db: Session,
    workspace_id: str,
    request: BrandScrapeCreate,
    background_tasks: BackgroundTasks,
) -> BrandScrape:
    ws_id = require_workspace_id(workspace_id)
    page_id = parse_page_id_from_url(request.page_url)
    search_query = parse_search_query_from_url(request.page_url)
    if not page_id and not search_query:
        raise HTTPException(
            status_code=400,
            detail="Invalid URL. Must be a Facebook Ads Library URL with view_all_page_id or q= parameter.",
        )

    brand_scrape = BrandScrape(
        workspace_id=ws_id,
        brand_name=request.brand_name,
        page_id=page_id or search_query,
        page_url=request.page_url,
        status="pending",
    )
    db.add(brand_scrape)
    db.commit()
    db.refresh(brand_scrape)

    async def run_scrape() -> None:
        scrape_db = SessionLocal()
        try:
            activate_workspace_rls(scrape_db, ws_id)
            scraper = BrandScraperService(scrape_db)
            record = (
                with_workspace(scrape_db.query(BrandScrape), ws_id, BrandScrape)
                .filter(BrandScrape.id == brand_scrape.id)
                .first()
            )
            if record is not None:
                await scraper.scrape_brand(record)
        except Exception as exc:
            capture_exception(exc, "research.run_scrape")
            scrape_db.rollback()
            activate_workspace_rls(scrape_db, ws_id)
            record = (
                with_workspace(scrape_db.query(BrandScrape), ws_id, BrandScrape)
                .filter(BrandScrape.id == brand_scrape.id)
                .first()
            )
            if record is not None:
                record.status = "failed"
                record.error_message = str(exc)[:500]
                scrape_db.commit()
        finally:
            scrape_db.close()

    background_tasks.add_task(run_scrape)
    return brand_scrape


def list_brand_scrapes(db: Session, workspace_id: str) -> list[BrandScrape]:
    ws_id = require_workspace_id(workspace_id)
    return (
        with_workspace(db.query(BrandScrape), ws_id, BrandScrape)
        .order_by(BrandScrape.created_at.desc())
        .all()
    )


def get_brand_scrape(
    db: Session,
    workspace_id: str,
    scrape_id: str,
) -> BrandScrape:
    ws_id = require_workspace_id(workspace_id)
    scrape = (
        with_workspace(db.query(BrandScrape), ws_id, BrandScrape)
        .filter(BrandScrape.id == scrape_id)
        .first()
    )
    if scrape is None:
        raise HTTPException(status_code=404, detail="Brand scrape not found")
    return scrape


async def delete_brand_scrape(
    db: Session,
    workspace_id: str,
    scrape_id: str,
) -> dict[str, str]:
    ws_id = require_workspace_id(workspace_id)
    scrape = (
        with_workspace(db.query(BrandScrape), ws_id, BrandScrape)
        .filter(BrandScrape.id == scrape_id)
        .first()
    )
    if scrape is None:
        raise HTTPException(status_code=404, detail="Brand scrape not found")
    scraper = BrandScraperService(db)
    if await scraper.delete_brand_scrape(scrape):
        return {"message": "Brand scrape deleted"}
    raise HTTPException(status_code=500, detail="Failed to delete brand scrape")
