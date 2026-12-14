"""Workspace-scoped creative asset provenance and registration services."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

try:
    from adstudio_time import utc_now
except ModuleNotFoundError:
    for _pkg_path in (
        Path(__file__).resolve().parents[4] / "packages/py",
        Path("/opt/adstudio/py"),
    ):
        if _pkg_path.exists() and str(_pkg_path) not in sys.path:
            sys.path.append(str(_pkg_path))
    from adstudio_time import utc_now

from app.creatives.schemas import CreativeMetadata
from app.slices.workspace_scope import require_workspace_id, with_workspace
from .models import CreativeAsset, CreativeEvent, GeneratedAd


def creative_now() -> datetime:
    """Return timezone-aware UTC timestamp for creative mutations."""
    return utc_now()


def lock_asset(db: Session, identity: str) -> None:
    """Acquire transaction-scoped advisory lock for creative asset updates."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 195558006))"),
        {"identity": identity},
    )


def record_creative_event(
    db: Session,
    asset: CreativeAsset,
    actor_id: str | None,
    action: str,
    details: dict[str, Any] | None = None,
    workspace_id: str | None = None,
) -> CreativeEvent:
    """Append an immutable workspace-scoped CreativeEvent row."""
    resolved_ws = require_workspace_id(workspace_id or asset.workspace_id)
    row = CreativeEvent(
        workspace_id=resolved_ws,
        asset_id=asset.id,
        actor_id=actor_id,
        action=action,
        details=details or {},
    )
    db.add(row)
    return row


def register_generated_asset(
    db: Session,
    ad: GeneratedAd,
    actor_id: str | None,
    workspace_id: str | None = None,
) -> CreativeAsset:
    """Idempotently register a GeneratedAd as a workspace-scoped CreativeAsset."""
    resolved_ws = require_workspace_id(workspace_id or ad.workspace_id)
    lock_asset(db, "generated:" + ad.id)
    existing = db.scalar(
        with_workspace(
            select(CreativeAsset).where(CreativeAsset.generated_ad_id == ad.id),
            resolved_ws,
            CreativeAsset,
        )
    )
    if existing:
        return existing

    context = {
        **(ad.generation_context or {}),
        "generated_ad_id": ad.id,
        "template_id": ad.template_id,
        "brand_id": ad.brand_id,
        "product_id": ad.product_id,
        "prompt": ad.prompt,
        "dimensions": ad.dimensions,
        "headline": ad.headline,
        "body": ad.body,
        "cta": ad.cta,
    }
    media_url = ad.video_url if ad.media_type == "video" else ad.image_url
    if not media_url:
        raise ValueError("Generated creative has no saved media")

    asset = CreativeAsset(
        workspace_id=resolved_ws,
        generated_ad_id=ad.id,
        source_type="system_generated",
        created_by_id=ad.created_by_id,
        registered_by_id=actor_id,
        name=(ad.headline or ad.size_name or "Generated creative")[:255],
        media_url=media_url,
        media_type=ad.media_type or "image",
        thumbnail_url=ad.thumbnail_url,
        generation_context=context,
        metadata_values=CreativeMetadata().model_dump(),
    )
    db.add(asset)
    db.flush()
    record_creative_event(db, asset, actor_id, "generated_registered", workspace_id=resolved_ws)
    return asset


def snapshot_creative_asset(asset: CreativeAsset) -> dict[str, Any]:
    """Return an immutable JSON-safe provenance snapshot for launch or analytics linking."""
    return deepcopy(
        {
            "asset_id": asset.id,
            "source_type": asset.source_type,
            "created_by_id": asset.created_by_id,
            "generated_ad_id": asset.generated_ad_id,
            "media_url": asset.media_url,
            "media_type": asset.media_type,
            "metadata": asset.metadata_values,
            "custom_tags": asset.custom_tags or {},
            "metadata_revision": asset.metadata_revision,
            "generation_context": asset.generation_context,
            "analysis_model": asset.analysis_model,
            "analyzed_by_id": asset.analyzed_by_id,
            "analyzed_at": asset.analyzed_at.isoformat() if asset.analyzed_at else None,
        }
    )
