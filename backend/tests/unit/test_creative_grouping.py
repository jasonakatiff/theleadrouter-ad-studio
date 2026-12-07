"""Unit tests for AI creative grouping normalization and Gemini integration."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.creatives import grouping
from app.creatives.schemas import CreativeGroupRequest


def _asset(asset_id, name="ad.png", media_type="image", **metadata):
    return SimpleNamespace(
        id=asset_id,
        name=name,
        media_type=media_type,
        metadata_values=metadata,
    )


def test_request_schema_validates_distinct_ids_and_mutually_exclusive_bounds():
    with pytest.raises(ValidationError):
        CreativeGroupRequest(creative_ids=["a"])
    with pytest.raises(ValidationError):
        CreativeGroupRequest(creative_ids=["a", "a"])
    with pytest.raises(ValidationError):
        CreativeGroupRequest(creative_ids=["a", "b"], group_count=2, max_per_group=1)
    valid = CreativeGroupRequest(creative_ids=["a", "b", "c"], group_count=2, base_name="  Summer  ")
    assert valid.base_name == "Summer"


def test_normalize_groups_reconciles_omissions_duplicates_and_unknown_ids():
    ordered = ["c1", "c2", "c3", "c4", "c5"]
    raw = [
        {"name": "UGC Videos", "rationale": "Presenter style", "creative_ids": ["c1", "c2", "hallucinated"]},
        {"name": "Studio Shots", "rationale": "Clean studio", "creative_ids": ["c2", "c3"]},
    ]
    result = grouping.normalize_groups(raw, ordered, group_count=2, base_name="Launch")
    assert len(result) == 2
    all_ids = [cid for group in result for cid in group["creative_ids"]]
    assert sorted(all_ids) == sorted(ordered)
    assert len(all_ids) == len(ordered)
    assert result[0]["name"] == "Launch - UGC Videos"
    assert result[1]["name"] == "Launch - Studio Shots"


def test_normalize_groups_enforces_max_per_group_and_exact_group_count():
    ordered = [f"c{i}" for i in range(1, 11)]
    raw = [
        {"name": "All Together", "rationale": "Same vibe", "creative_ids": ordered},
    ]
    capped = grouping.normalize_groups(raw, ordered, max_per_group=3)
    assert all(1 <= len(group["creative_ids"]) <= 3 for group in capped)
    assert sorted(cid for g in capped for cid in g["creative_ids"]) == sorted(ordered)

    exact = grouping.normalize_groups(raw, ordered, group_count=4)
    assert len(exact) == 4
    assert sorted(cid for g in exact for cid in g["creative_ids"]) == sorted(ordered)

    merged = grouping.normalize_groups(
        [{"name": f"G{i}", "rationale": "r", "creative_ids": [cid]} for i, cid in enumerate(ordered)],
        ordered,
        group_count=3,
    )
    assert len(merged) == 3
    assert sorted(cid for g in merged for cid in g["creative_ids"]) == sorted(ordered)


def test_suggest_creative_groups_calls_gemini_and_returns_normalized_groups(monkeypatch):
    assets = [
        _asset("c1", "ugc-1.mp4", "video", visual_style="ugc handheld", messaging_angle="pain relief"),
        _asset("c2", "ugc-2.mp4", "video", visual_style="ugc handheld", messaging_angle="fast relief"),
        _asset("c3", "studio-1.png", "image", visual_style="studio minimal", messaging_angle="50% off"),
        _asset("c4", "studio-2.png", "image", visual_style="studio minimal", messaging_angle="bundle deal"),
    ]
    captured = {}

    def fake_request_json(client, method, url, key, retry=False, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs["json"]
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "groups": [
                                            {
                                                "name": "UGC Pain Relief",
                                                "rationale": "Handheld testimonial videos.",
                                                "creative_ids": ["c1", "c2"],
                                            },
                                            {
                                                "name": "Studio Offers",
                                                "rationale": "Studio product shots highlighting discounts.",
                                                "creative_ids": ["c3", "c4"],
                                            },
                                        ]
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        }

    monkeypatch.setattr(grouping, "require_provider_key", lambda name: "test-gemini-key")
    monkeypatch.setattr(grouping, "request_json", fake_request_json)

    groups = grouping.suggest_creative_groups(assets, group_count=2, base_name="Q4")
    assert len(groups) == 2
    assert groups[0] == {
        "label": "UGC Pain Relief",
        "name": "Q4 - UGC Pain Relief",
        "rationale": "Handheld testimonial videos.",
        "creative_ids": ["c1", "c2"],
    }
    assert groups[1]["name"] == "Q4 - Studio Offers"
    assert groups[1]["creative_ids"] == ["c3", "c4"]
    assert "Create exactly 2 ad groups." in captured["json"]["contents"][0]["parts"][0]["text"]


def test_group_suggestions_endpoint_handles_missing_and_provider_errors(monkeypatch):
    from unittest.mock import Mock
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from slowapi import _rate_limit_exceeded_handler
    from slowapi.errors import RateLimitExceeded
    from app.creatives import api as creatives_api
    from app.core.deps import get_current_active_user
    from app.core.rate_limit import limiter
    from app.database import get_db

    user = SimpleNamespace(
        id="user-1",
        is_active=True,
        is_superuser=True,
        has_permission=lambda _perm: True,
        has_role=lambda _role: True,
    )
    assets = [_asset("c1", "a.png"), _asset("c2", "b.png")]
    db = Mock()
    db.scalars.return_value.all.return_value = assets

    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    application = FastAPI()
    application.state.limiter = limiter
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    application.include_router(creatives_api.router, prefix="/api/v1/creatives")
    application.dependency_overrides[get_db] = lambda: db
    application.dependency_overrides[get_current_active_user] = lambda: user

    with TestClient(application) as client:
        # Missing creative returns 404
        missing_resp = client.post(
            "/api/v1/creatives/group-suggestions",
            json={"creative_ids": ["c1", "does-not-exist"], "group_count": 2},
        )
        assert missing_resp.status_code == 404

        # Provider error returns 502 without leaking secret/internal details
        monkeypatch.setattr(
            creatives_api,
            "suggest_creative_groups",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                RuntimeError("internal-secret-must-not-leak")
            ),
        )
        err_resp = client.post(
            "/api/v1/creatives/group-suggestions",
            json={"creative_ids": ["c1", "c2"], "group_count": 2},
        )
        assert err_resp.status_code == 502
        assert "internal-secret" not in err_resp.text

        # Success returns groups and model
        monkeypatch.setattr(
            creatives_api,
            "suggest_creative_groups",
            lambda *args, **kwargs: [
                {
                    "label": "Group A",
                    "name": "Group A",
                    "rationale": "Matching visuals.",
                    "creative_ids": ["c1", "c2"],
                }
            ],
        )
        ok_resp = client.post(
            "/api/v1/creatives/group-suggestions",
            json={"creative_ids": ["c1", "c2"], "group_count": 2},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["groups"][0]["creative_ids"] == ["c1", "c2"]
        assert body["model"]

        # Rate limit triggers 429 after 10 requests in a minute (3 already sent above)
        for _ in range(7):
            assert (
                client.post(
                    "/api/v1/creatives/group-suggestions",
                    json={"creative_ids": ["c1", "c2"], "group_count": 2},
                ).status_code
                == 200
            )
        limited = client.post(
            "/api/v1/creatives/group-suggestions",
            json={"creative_ids": ["c1", "c2"], "group_count": 2},
        )
        assert limited.status_code == 429
    limiter.reset()

