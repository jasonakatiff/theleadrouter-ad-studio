# @moved-to backend/app/slices/analytics/models.py
"""Compatibility barrel re-exporting analytics slice models."""

from app.slices.analytics import AnalyticsSettings, AnalyticsSource, AnalyticsAccount, AnalyticsAd, AnalyticsInsight, AnalyticsStagedRow, AnalyticsAudit, generate_uuid, new_id

__all__ = ["AnalyticsSettings", "AnalyticsSource", "AnalyticsAccount", "AnalyticsAd", "AnalyticsInsight", "AnalyticsStagedRow", "AnalyticsAudit", "generate_uuid", "new_id"]
