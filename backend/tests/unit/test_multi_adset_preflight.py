"""Unit tests for multi-ad-set campaign preflight validation."""

from unittest.mock import Mock

from app.api.v1 import campaign_settings
from app.api.v1 import facebook as facebook_api


def _mock_facebook_service():
    service = Mock()
    service.get_account_details.return_value = {
        "id": "act_123",
        "name": "Test Account",
        "currency": "USD",
        "timezone_name": "UTC",
        "min_daily_budget": 100,
    }
    service.get_pages.return_value = [{"id": "page_1", "name": "Test Page"}]
    service.get_instagram_accounts.return_value = []
    return service


def _base_adset(local_id, name, daily_budget="25"):
    return {
        "id": local_id,
        "name": name,
        "optimizationGoal": "OFFSITE_CONVERSIONS",
        "dailyBudget": daily_budget,
        "bidStrategy": "LOWEST_COST_WITHOUT_CAP",
        "bidAmount": "",
        "targeting": {
            "geo_locations": {"countries": ["US"]},
            "ageMin": 18,
            "ageMax": 65,
            "publisher_platforms": ["facebook"],
        },
        "advantageAudience": 0,
        "startTime": "2099-01-01T12:00",
        "pixelId": "px_1",
        "conversionEvent": "PURCHASE",
        "attributionSetting": "7d_click",
        "status": "PAUSED",
        "isExisting": False,
    }


def test_preflight_validates_multiple_adsets_and_manual_group_copy(monkeypatch):
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: _mock_facebook_service())
    payload = campaign_settings.PreflightRequest(
        ad_account_id="act_123",
        campaignData={
            "name": "Multi Test",
            "objective": "OUTCOME_SALES",
            "budgetType": "ABO",
            "isExisting": False,
        },
        adsetData=_base_adset("base", "Base", "25"),
        adsetsData=[
            _base_adset("g1", "Group One", "25"),
            _base_adset("g2", "Group Two", "40"),
        ],
        creativeData={
            "groupMode": "manual",
            "pageId": "page_1",
            "instagramId": None,
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "utm_source=meta",
            "cta": "LEARN_MORE",
            "creatives": [],
            "bodies": [""],
            "headlines": [""],
            "adGroups": [
                {
                    "id": "g1",
                    "name": "Group One",
                    "creatives": [{"id": "c1", "name": "img1.png", "mediaType": "image"}],
                    "headlines": ["Headline One"],
                    "bodies": ["Body One"],
                    "description": "Desc One",
                },
                {
                    "id": "g2",
                    "name": "Group Two",
                    "creatives": [{"id": "c2", "name": "img2.png", "mediaType": "image"}],
                    "headlines": ["Headline Two"],
                    "bodies": ["Body Two"],
                    "description": "Desc Two",
                },
            ],
        },
        adsData=[
            {"id": "ad1", "adGroupId": "g1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0},
            {"id": "ad2", "adGroupId": "g2", "name": "Ad 2", "creativeId": "c2", "headlineIndex": 0, "bodyIndex": 0},
        ],
    )

    result = campaign_settings.preflight(payload, db=Mock(), user=Mock())
    assert len(result["adsets"]) == 2
    assert result["adsets"][0]["name"] == "Group One"
    assert result["adsets"][0]["daily_budget"] == 2500
    assert result["adsets"][1]["name"] == "Group Two"
    assert result["adsets"][1]["daily_budget"] == 4000
    assert len(result["ads"]) == 2
    assert result["ads"][0]["adset_name"] == "Group One"
    assert result["ads"][0]["headline"] == "Headline One"
    assert result["ads"][0]["description"] == "Desc One"
    assert result["ads"][1]["adset_name"] == "Group Two"
    assert result["ads"][1]["headline"] == "Headline Two"
    assert result["ads"][1]["description"] == "Desc Two"


def test_preflight_rejects_below_minimum_budget_in_second_adset(monkeypatch):
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: _mock_facebook_service())
    payload = campaign_settings.PreflightRequest(
        ad_account_id="act_123",
        campaignData={
            "name": "Multi Test",
            "objective": "OUTCOME_SALES",
            "budgetType": "ABO",
            "isExisting": False,
        },
        adsetData=_base_adset("base", "Base", "25"),
        adsetsData=[
            _base_adset("g1", "Group One", "25"),
            _base_adset("g2", "Group Two", "0.50"),
        ],
        creativeData={
            "pageId": "page_1",
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "",
            "creatives": [{"id": "c1", "name": "img1.png", "mediaType": "image"}],
            "headlines": ["H"],
            "bodies": ["B"],
        },
        adsData=[
            {"id": "ad1", "adGroupId": "g1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0},
        ],
    )
    response = campaign_settings.preflight(payload, db=Mock(), user=Mock())
    assert response.status_code == 400


def test_preflight_rejects_existing_adset_in_multi_group_launch(monkeypatch):
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: _mock_facebook_service())
    existing = _base_adset("g1", "Existing", "25")
    existing["isExisting"] = True
    payload = campaign_settings.PreflightRequest(
        ad_account_id="act_123",
        campaignData={"name": "Multi Test", "objective": "OUTCOME_SALES", "budgetType": "ABO", "isExisting": False},
        adsetData=_base_adset("base", "Base", "25"),
        adsetsData=[existing, _base_adset("g2", "Group Two", "25")],
        creativeData={
            "pageId": "page_1",
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "",
            "creatives": [{"id": "c1", "name": "img1.png", "mediaType": "image"}],
            "headlines": ["H"],
            "bodies": ["B"],
        },
        adsData=[
            {"id": "ad1", "adGroupId": "g1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0},
        ],
    )
    response = campaign_settings.preflight(payload, db=Mock(), user=Mock())
    assert response.status_code == 400


def test_preflight_validates_split_mode_even_with_empty_group_arrays(monkeypatch):
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: _mock_facebook_service())
    payload = campaign_settings.PreflightRequest(
        ad_account_id="act_123",
        campaignData={"name": "Split Test", "objective": "OUTCOME_SALES", "budgetType": "ABO", "isExisting": False},
        adsetData=_base_adset("base", "Base", "25"),
        adsetsData=[
            _base_adset("g1", "Split - Group 1", "25"),
            _base_adset("g2", "Split - Group 2", "25"),
        ],
        creativeData={
            "groupMode": "split_even",
            "pageId": "page_1",
            "instagramId": None,
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "utm_source=meta",
            "cta": "LEARN_MORE",
            "creatives": [
                {"id": "c1", "name": "img1.png", "mediaType": "image"},
                {"id": "c2", "name": "img2.png", "mediaType": "image"},
            ],
            "headlines": ["Shared Headline"],
            "bodies": ["Shared Body"],
            "description": "Shared Desc",
            "adGroups": [
                {
                    "id": "g1",
                    "name": "Split - Group 1",
                    "creativeIds": ["c1"],
                    "creatives": [],
                    "headlines": [""],
                    "bodies": [""],
                    "description": "",
                },
                {
                    "id": "g2",
                    "name": "Split - Group 2",
                    "creativeIds": ["c2"],
                    "creatives": [],
                    "headlines": [""],
                    "bodies": [""],
                    "description": "",
                },
            ],
        },
        adsData=[
            {"id": "ad1", "adGroupId": "g1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0},
            {"id": "ad2", "adGroupId": "g2", "name": "Ad 2", "creativeId": "c2", "headlineIndex": 0, "bodyIndex": 0},
        ],
    )
    result = campaign_settings.preflight(payload, db=Mock(), user=Mock())
    assert len(result["adsets"]) == 2
    assert len(result["ads"]) == 2
    assert result["ads"][0]["headline"] == "Shared Headline"
    assert result["ads"][0]["description"] == "Shared Desc"
    assert result["ads"][1]["adset_name"] == "Split - Group 2"

    # Assigning a creative outside the group's creativeIds is rejected.
    bad_payload = payload.model_copy(
        update={
            "adsData": [
                {"id": "ad1", "adGroupId": "g1", "name": "Ad 1", "creativeId": "c2", "headlineIndex": 0, "bodyIndex": 0},
            ]
        }
    )
    bad_resp = campaign_settings.preflight(bad_payload, db=Mock(), user=Mock())
    assert bad_resp.status_code == 400


def test_preflight_rejects_negative_indices_bool_indices_and_invalid_fb_adset_id(monkeypatch):
    monkeypatch.setattr(facebook_api, "get_facebook_service", lambda db, user: _mock_facebook_service())
    base_kwargs = dict(
        ad_account_id="act_123",
        campaignData={"name": "Validation Test", "objective": "OUTCOME_SALES", "budgetType": "ABO", "isExisting": False},
        adsetData=_base_adset("base", "Base", "25"),
        creativeData={
            "pageId": "page_1",
            "websiteUrl": "https://example.com/offer",
            "urlParameters": "",
            "creatives": [{"id": "c1", "name": "img1.png", "mediaType": "image"}],
            "headlines": ["H"],
            "bodies": ["B"],
        },
    )
    for bad_ad in [
        {"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": -1, "bodyIndex": 0},
        {"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": -1},
        {"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": True, "bodyIndex": 0},
        {"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": "0", "bodyIndex": 0},
    ]:
        resp = campaign_settings.preflight(
            campaign_settings.PreflightRequest(**base_kwargs, adsData=[bad_ad]),
            db=Mock(),
            user=Mock(),
        )
        assert resp.status_code == 400

    bad_existing = _base_adset("base", "Base", "25")
    bad_existing["isExisting"] = True
    bad_existing["fbAdsetId"] = "../me/accounts"
    resp = campaign_settings.preflight(
        campaign_settings.PreflightRequest(
            **{**base_kwargs, "adsetData": bad_existing},
            adsData=[{"id": "ad1", "name": "Ad 1", "creativeId": "c1", "headlineIndex": 0, "bodyIndex": 0}],
        ),
        db=Mock(),
        user=Mock(),
    )
    assert resp.status_code == 400
