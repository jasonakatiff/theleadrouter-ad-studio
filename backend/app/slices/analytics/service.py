"""Workspace-scoped analytics audit and cross-platform observation services."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

try:
    from adstudio_time import utc_now, validate_timezone
except ModuleNotFoundError:
    for _pkg_path in (
        Path(__file__).resolve().parents[4] / "packages/py",
        Path("/opt/adstudio/py"),
    ):
        if _pkg_path.exists() and str(_pkg_path) not in sys.path:
            sys.path.append(str(_pkg_path))
    from adstudio_time import utc_now, validate_timezone

from app.analytics import config
from app.delivery.provider import decimal_value
from app.slices.delivery import AdInsight, ManagedAd
from app.slices.workspace_scope import require_workspace_id, with_workspace
from .models import (
    AnalyticsAccount,
    AnalyticsAd,
    AnalyticsAudit,
    AnalyticsInsight,
    AnalyticsSource,
)


def analytics_now() -> datetime:
    """Return timezone-aware UTC timestamp for analytics operations."""
    return utc_now()


def record_analytics_audit(
    db: Session,
    workspace_id: str,
    actor_id: str | None,
    subject: str,
    action: str,
    details: dict[str, Any],
) -> AnalyticsAudit:
    """Append a workspace-scoped AnalyticsAudit row."""
    resolved_ws = require_workspace_id(workspace_id)
    row = AnalyticsAudit(
        workspace_id=resolved_ws,
        actor_id=actor_id,
        subject_id=subject,
        action=action,
        details=details,
    )
    db.add(row)
    return row


def _action_value(values: Any, event_name: str) -> str | None:
    if values is None:
        return None
    found = [r.get("value", "0") for r in values if r.get("action_type") == event_name]
    if len(found) > 1:
        raise ValueError(
            "Duplicate conversion event values prevent a reliable comparison"
        )
    return str(decimal_value(found[0] if found else "0"))


def collect_workspace_observations(
    db: Session,
    workspace_id: str,
    user: Any,
    options: Any,
    platform: str | None = None,
    account_id: str | None = None,
    all_users: bool = False,
) -> list[dict[str, Any]]:
    """Collect workspace-scoped Google, TikTok, and Meta daily ad observations."""
    resolved_ws = require_workspace_id(workspace_id)
    since = (
        analytics_now() - timedelta(days=options.days + options.maturity_days + 2)
    ).date()
    rows: list[dict[str, Any]] = []

    if platform in {None, "google", "tiktok"}:
        q = with_workspace(
            select(AnalyticsInsight, AnalyticsAd, AnalyticsAccount, AnalyticsSource)
            .join(AnalyticsAd, AnalyticsInsight.ad_id == AnalyticsAd.id)
            .join(AnalyticsAccount, AnalyticsAd.account_id == AnalyticsAccount.id)
            .join(AnalyticsSource, AnalyticsAccount.source_id == AnalyticsSource.id)
            .where(AnalyticsInsight.report_date >= since),
            resolved_ws,
            AnalyticsInsight,
            AnalyticsAd,
            AnalyticsAccount,
            AnalyticsSource,
        )
        if not all_users:
            q = q.where(AnalyticsSource.owner_id == user.id)
        if platform:
            q = q.where(AnalyticsSource.platform == platform)
        if account_id:
            q = q.where(AnalyticsAccount.external_id == account_id)

        for insight, ad, account, source in db.execute(
            q.order_by(AnalyticsInsight.report_date.desc(), AnalyticsInsight.id).limit(
                config.MAX_ANALYSIS_ROWS + 1
            )
        ):
            rows.append(
                dict(
                    id=insight.id,
                    ad_key=ad.id,
                    external_ad_id=ad.external_id,
                    name=ad.name,
                    platform=source.platform,
                    account_id=account.external_id,
                    account_name=account.name,
                    currency=insight.currency,
                    timezone=validate_timezone(insight.timezone),
                    attribution=insight.dataset,
                    report_date=insight.report_date.isoformat(),
                    snapshot=ad.creative_snapshot,
                    linked_by_id=ad.linked_by_id,
                    launched_by_id=None,
                    **{
                        k: insight.dimensions.get(k)
                        for k in ("campaign_id", "group_id", "objective", "format")
                    },
                    **{
                        k: (
                            str(getattr(insight, k))
                            if getattr(insight, k) is not None
                            else None
                        )
                        for k in (
                            "impressions",
                            "clicks",
                            "spend",
                            "conversions",
                            "conversion_value",
                        )
                    },
                    imported_at=insight.imported_at.isoformat(),
                )
            )

    if platform in {None, "meta"}:
        meta_q = with_workspace(
            select(AdInsight, ManagedAd)
            .join(ManagedAd, AdInsight.managed_ad_id == ManagedAd.id)
            .where(AdInsight.report_date >= since),
            resolved_ws,
            AdInsight,
            ManagedAd,
        )
        if not all_users:
            meta_q = meta_q.where(ManagedAd.owner_id == user.id)
        if account_id:
            meta_q = meta_q.where(ManagedAd.account_id == account_id)

        for insight, ad in db.execute(
            meta_q.order_by(AdInsight.report_date.desc(), AdInsight.id).limit(
                config.MAX_ANALYSIS_ROWS + 1
            )
        ):
            rows.append(
                dict(
                    id=insight.id,
                    ad_key="meta:" + ad.id,
                    external_ad_id=ad.fb_ad_id,
                    name=ad.name,
                    platform="meta",
                    account_id=ad.account_id,
                    account_name=ad.account_id,
                    currency=insight.currency,
                    timezone=validate_timezone(insight.account_timezone),
                    attribution=insight.dataset + ":" + options.meta_conversion_event,
                    report_date=insight.report_date.isoformat(),
                    snapshot=ad.creative_snapshot,
                    linked_by_id=None,
                    launched_by_id=ad.owner_id,
                    campaign_id=None,
                    group_id=ad.fb_adset_id,
                    objective="adset_defined",
                    format=(ad.creative_snapshot or {}).get("media_type"),
                    impressions=str(insight.impressions),
                    clicks=str(insight.clicks),
                    spend=str(insight.spend),
                    conversions=_action_value(
                        insight.actions, options.meta_conversion_event
                    ),
                    conversion_value=_action_value(
                        insight.action_values, options.meta_conversion_event
                    ),
                    imported_at=insight.imported_at.isoformat(),
                )
            )

    if len(rows) > config.MAX_ANALYSIS_ROWS:
        raise ValueError(
            "Select a platform, account or shorter period; the report exceeds 50,000 daily rows"
        )
    return rows
