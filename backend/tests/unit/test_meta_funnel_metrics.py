"""Unit tests for single-call Meta creative funnel metrics and pattern scoring."""

from datetime import date, datetime, timezone
from unittest.mock import Mock

import pytest

from app.analytics.patterns import analyze_patterns
from app.analytics.reporting import extract_meta_funnel_metrics
from app.analytics.schemas import PatternConfig
from app.delivery.provider import DeliveryProvider, ProviderError
from app.delivery.sync import extract_extra_metrics

NOW = datetime(2026, 9, 8, 12, tzinfo=timezone.utc)


def test_start_report_requests_funnel_video_and_ranking_fields_in_one_call():
    provider = DeliveryProvider.__new__(DeliveryProvider)
    captured = {}

    def fake_request(method, path, params=None):
        captured["method"] = method
        captured["path"] = path
        captured["params"] = params
        return {"report_run_id": "999888777"}

    provider.request = fake_request
    report_id = provider.start_report("act_123", date(2026, 9, 1), date(2026, 9, 2))
    assert report_id == "999888777"
    assert captured["method"] == "POST"
    assert captured["path"] == "act_123/insights"
    fields = set(captured["params"]["fields"].split(","))
    assert {
        "outbound_clicks",
        "video_thruplay_watched_actions",
        "video_p25_watched_actions",
        "video_p50_watched_actions",
        "video_p75_watched_actions",
        "video_p95_watched_actions",
        "video_p100_watched_actions",
        "video_avg_time_watched_actions",
        "quality_ranking",
        "engagement_rate_ranking",
        "conversion_rate_ranking",
    }.issubset(fields)
    # Keep Meta compute score light: do not request unique reach/frequency.
    assert "reach" not in fields
    assert "frequency" not in fields


def test_extract_extra_metrics_validates_types_and_bounds():
    assert extract_extra_metrics({"impressions": "100"}) is None
    extracted = extract_extra_metrics(
        {
            "outbound_clicks": [{"action_type": "outbound_click", "value": "12"}],
            "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "45"}],
            "quality_ranking": "ABOVE_AVERAGE",
            "engagement_rate_ranking": "AVERAGE",
        }
    )
    assert extracted["outbound_clicks"] == [{"action_type": "outbound_click", "value": "12"}]
    assert extracted["quality_ranking"] == "ABOVE_AVERAGE"

    with pytest.raises(ProviderError):
        extract_extra_metrics({"outbound_clicks": "not-a-list"})
    with pytest.raises(ProviderError):
        extract_extra_metrics({"quality_ranking": "X" * 65})


def test_extract_meta_funnel_metrics_supports_new_fields_and_historical_fallbacks():
    # Historical row (extra_metrics=None) falls back to link_click and individual engagements
    historical = extract_meta_funnel_metrics(
        [
            {"action_type": "link_click", "value": "18"},
            {"action_type": "video_view", "value": "120"},
            {"action_type": "post_reaction", "value": "7"},
            {"action_type": "comment", "value": "3"},
        ],
        None,
    )
    assert historical["outbound_clicks"] == "18"
    assert historical["video_3s_views"] == "120"
    assert historical["thruplays"] is None
    assert historical["engagements"] == "10"
    assert historical["quality_ranking"] is None

    # Full row uses outbound_clicks, thruplays, retention curve, and drops UNKNOWN rankings
    full = extract_meta_funnel_metrics(
        [
            {"action_type": "link_click", "value": "25"},
            {"action_type": "video_view", "value": "200"},
            {"action_type": "post_engagement", "value": "55"},
        ],
        {
            "outbound_clicks": [{"action_type": "outbound_click", "value": "20"}],
            "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "80"}],
            "video_p50_watched_actions": [{"action_type": "video_view", "value": "90"}],
            "video_avg_time_watched_actions": [{"action_type": "video_view", "value": "9"}],
            "quality_ranking": "ABOVE_AVERAGE",
            "engagement_rate_ranking": "UNKNOWN",
            "conversion_rate_ranking": "AVERAGE",
        },
    )
    assert full["outbound_clicks"] == "20"
    assert full["thruplays"] == "80"
    assert full["video_p50"] == "90"
    assert full["video_avg_watch_seconds"] == "9"
    assert full["engagements"] == "55"
    assert full["quality_ranking"] == "ABOVE_AVERAGE"
    assert full["engagement_rate_ranking"] is None
    assert full["conversion_rate_ranking"] == "AVERAGE"


@pytest.mark.parametrize(
    "metric",
    ["outbound_ctr", "hook_rate", "hold_rate", "cvr", "engagement_rate", "spend_share", "cpm"],
)
def test_pattern_engine_scores_all_new_funnel_metrics(metric):
    rows = []
    for group in range(3):
        for i in range(12):
            winner = i < 3
            rows.append(
                dict(
                    ad_key=f"meta:{group}-{i}",
                    external_ad_id=f"{group}{i:02d}",
                    platform="meta",
                    account_id="act_123",
                    currency="USD",
                    attribution="daily:7d_click,1d_view:lead",
                    group_id=f"adset-{group}",
                    objective="adset_defined",
                    format="video",
                    report_date="2026-09-04",
                    timezone="UTC",
                    impressions="2000",
                    clicks="100",
                    outbound_clicks="80" if winner else "10",
                    video_3s_views="900" if winner else "200",
                    thruplays="450" if winner else "20",
                    engagements="300" if winner else "30",
                    spend=("20.00" if winner else "80.00") if metric == "cpm" else ("200.00" if winner else "20.00"),
                    conversions="20" if winner else "1",
                    conversion_value="400.00" if winner else "20.00",
                    snapshot={
                        "asset_id": f"asset-{group}-{i}",
                        "media_type": "video",
                        "metadata_revision": 1,
                        "metadata": {
                            "visual_style": "ugc" if winner else "studio",
                        },
                        "generation_context": {},
                        "source_type": "external_upload",
                        "created_by_id": "buyer-1",
                    },
                )
            )
    result = analyze_patterns(rows, PatternConfig(metric=metric), now=NOW)
    assert result["coverage"]["eligible_creatives"] == 36
    assert result["coverage"]["winners"] == 9
    ugc = next(
        item
        for item in result["data"]
        if item["traits"] == [{"field": "visual_style", "value": "ugc"}]
    )
    assert ugc["winner_count"] == 9
    assert ugc["evidence"] == "supported"
