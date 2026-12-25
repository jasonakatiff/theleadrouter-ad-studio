"""Campaign presets, tracking defaults, and preflight router for the delivery slice."""

from datetime import datetime, timezone
import re
import sys
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field, validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.deps import get_current_active_user, require_permission
from app.database import get_db
from app.services.campaign_validation import (
    CampaignValidationError,
    adset_params,
    campaign_params,
    validate_objective,
)
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception
from .models import CampaignPreference, CampaignPreset


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def _capture(error: BaseException, location: str) -> None:
    fn = _shim("app.api.v1.campaign_settings", "capture_exception", capture_exception)
    fn(error, location)


def failure(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details}},
    )


class SettingsRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                _capture(error, "campaign_settings.route")
                details = [
                    {"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                    for item in error.errors()
                ]
                return failure(
                    422, "VALIDATION_ERROR", "Check the supplied settings.", details
                )
            except HTTPException as error:
                _capture(error, "campaign_settings.route")
                return failure(
                    error.status_code,
                    (
                        "UNAUTHORIZED"
                        if error.status_code == 401
                        else (
                            "FORBIDDEN"
                            if error.status_code == 403
                            else "REQUEST_FAILED"
                        )
                    ),
                    str(error.detail),
                )

        return route


campaign_settings_router = APIRouter(route_class=SettingsRoute)


class PresetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    vertical: str = Field(default="", max_length=120)
    ad_account_id: str = Field(min_length=1, max_length=80)
    settings: Dict[str, Any]

    @validator("name")
    def name_not_blank(cls, value):
        if not value.strip():
            raise ValueError("Preset name is required.")
        return value.strip()

    @validator("settings")
    def settings_only(cls, value):
        allowed = {
            "campaignData": {
                "objective",
                "budgetType",
                "dailyBudget",
                "bidStrategy",
                "bidAmount",
                "status",
                "specialAdCategories",
                "specialAdCategoryCountries",
            },
            "adsetData": {
                "optimizationGoal",
                "dailyBudget",
                "bidStrategy",
                "bidAmount",
                "targeting",
                "advantageAudience",
                "pixelId",
                "conversionEvent",
                "attributionSetting",
                "status",
            },
            "creativeData": {
                "bodies",
                "headlines",
                "description",
                "cta",
                "websiteUrl",
                "pageId",
                "instagramId",
                "urlParameters",
            },
        }
        for section, data in value.items():
            if (
                section not in allowed
                or not isinstance(data, dict)
                or set(data) - allowed[section]
            ):
                raise ValueError(
                    "Preset contains unsupported fields. Save settings without IDs, files, or credentials."
                )
        return value

    class Config:
        extra = "forbid"


def preset_json(row: CampaignPreset) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "vertical": row.vertical,
        "ad_account_id": row.ad_account_id,
        "settings": row.settings,
        "updated_at": row.updated_at.astimezone(timezone.utc).isoformat(),
    }


@campaign_settings_router.get("/presets")
def list_presets(
    ad_account_id: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    query = with_workspace(
        select(CampaignPreset).where(CampaignPreset.user_id == ctx.user.id),
        ctx.workspace_id,
        CampaignPreset,
    )
    if ad_account_id:
        query = query.where(CampaignPreset.ad_account_id == ad_account_id)
    total = int(ctx.db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = ctx.db.scalars(
        query.order_by(CampaignPreset.name, CampaignPreset.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "data": [preset_json(row) for row in rows],
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": offset + len(rows) < total,
        },
    }


@campaign_settings_router.post("/presets", status_code=201)
def create_preset(
    payload: PresetRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    row = CampaignPreset(
        workspace_id=require_workspace_id(ctx.workspace_id),
        user_id=user.id,
        name=payload.name,
        vertical=payload.vertical,
        ad_account_id=payload.ad_account_id,
        settings=payload.settings,
    )
    ctx.db.add(row)
    ctx.db.commit()
    ctx.db.refresh(row)
    return preset_json(row)


@campaign_settings_router.put("/presets/{preset_id}")
def update_preset(
    preset_id: str,
    payload: PresetRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    row = ctx.db.scalar(
        with_workspace(
            select(CampaignPreset).where(
                CampaignPreset.id == preset_id,
                CampaignPreset.user_id == user.id,
            ),
            ctx.workspace_id,
            CampaignPreset,
        )
    )
    if not row:
        return failure(404, "NOT_FOUND", "Preset not found.")
    row.name = payload.name
    row.vertical = payload.vertical
    row.ad_account_id = payload.ad_account_id
    row.settings = payload.settings
    ctx.db.commit()
    ctx.db.refresh(row)
    return preset_json(row)


@campaign_settings_router.delete("/presets/{preset_id}", status_code=204)
def delete_preset(
    preset_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    row = ctx.db.scalar(
        with_workspace(
            select(CampaignPreset).where(
                CampaignPreset.id == preset_id,
                CampaignPreset.user_id == user.id,
            ),
            ctx.workspace_id,
            CampaignPreset,
        )
    )
    if not row:
        return failure(404, "NOT_FOUND", "Preset not found.")
    ctx.db.delete(row)
    ctx.db.commit()
    return Response(status_code=204)


class PreferenceRequest(BaseModel):
    urlParameters: str = Field(max_length=2048)

    @validator("urlParameters")
    def valid_parameters(cls, value):
        if value.startswith("?") or any(c.isspace() for c in value) or "#" in value:
            raise ValueError(
                "Use URL parameters without a leading ?, whitespace, or #."
            )
        return value

    class Config:
        extra = "forbid"


@campaign_settings_router.get("/tracking-defaults")
def get_tracking_defaults(
    ad_account_id: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    account = (
        db.get(CampaignPreference, f"user:{user.id}:account:{ad_account_id}")
        if ad_account_id
        else None
    )
    system = db.get(CampaignPreference, "system")
    return {
        "urlParameters": (
            (account or system).settings["urlParameters"] if account or system else None
        ),
        "scope": "account" if account else "system",
    }


@campaign_settings_router.put("/tracking-defaults")
def save_tracking_defaults(
    payload: PreferenceRequest,
    scope: str = Query("account", regex="^(account|system)$"),
    ad_account_id: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    if scope == "system" and not (
        user.is_superuser or any(role.name == "admin" for role in user.roles)
    ):
        return failure(
            403, "FORBIDDEN", "Only administrators can change system tracking defaults."
        )
    if scope == "account" and not ad_account_id:
        return failure(400, "ACCOUNT_REQUIRED", "Select an ad account.")
    key = "system" if scope == "system" else f"user:{user.id}:account:{ad_account_id}"
    pref_settings = {"urlParameters": payload.urlParameters}
    db.execute(
        insert(CampaignPreference)
        .values(id=key, settings=pref_settings)
        .on_conflict_do_update(
            index_elements=["id"],
            set_={"settings": pref_settings, "updated_at": datetime.now(timezone.utc)},
        )
    )
    db.commit()
    return pref_settings


class PreflightRequest(BaseModel):
    ad_account_id: str = Field(min_length=1)
    campaignData: Dict[str, Any]
    adsetData: Dict[str, Any]
    adsetsData: Optional[List[Dict[str, Any]]] = Field(
        default=None, min_length=1, max_length=50
    )
    creativeData: Dict[str, Any]
    adsData: List[Dict[str, Any]] = Field(min_length=1, max_length=500)

    class Config:
        extra = "forbid"


def _validate_new_adset(raw_adset, campaign, account):
    adset = dict(raw_adset)
    if not adset.get("name", "").strip():
        raise CampaignValidationError("Ad Set Name is required.")
    validate_objective(
        campaign["objective"],
        adset.get("optimizationGoal"),
        adset.get("conversionEvent"),
    )
    adset.update(
        objective=campaign["objective"],
        campaign_id=campaign.get("fbCampaignId") or "<new campaign>",
        budgetType=campaign["budgetType"],
    )
    if campaign["budgetType"] == "CBO":
        adset.update(
            bidStrategy=campaign.get("bidStrategy"),
            bidAmount=campaign.get("bidAmount"),
        )
    adset_review = adset_params(
        {**adset, "status": "PAUSED"},
        account.get("timezone_name"),
        currency=account.get("currency"),
    )
    minimum = int(account.get("min_daily_budget") or 1)
    if adset_review.get("daily_budget", minimum) < minimum:
        raise CampaignValidationError(
            "Daily budget is below the ad account minimum."
        )
    if not adset_review["targeting"].get("geo_locations"):
        raise CampaignValidationError("Include at least one location.")
    if not adset_review.get("start_time") or datetime.fromisoformat(
        adset_review["start_time"].replace("Z", "+00:00")
    ) <= datetime.now(timezone.utc):
        raise CampaignValidationError("Start time must be in the future.")
    return adset_review


@campaign_settings_router.post("/preflight")
def preflight(
    payload: PreflightRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("campaigns:write")),
):
    from facebook_business.adobjects.adset import AdSet
    from facebook_business.adobjects.campaign import Campaign
    from .routes_facebook import get_facebook_service as default_get_fb

    get_fb = _shim("app.api.v1.facebook", "get_facebook_service", default_get_fb)
    service = get_fb(db, user)
    try:
        account = service.get_account_details(payload.ad_account_id)
        campaign, adset, creative = (
            dict(payload.campaignData),
            dict(payload.adsetData),
            payload.creativeData,
        )
        adsets_input = payload.adsetsData
        if adsets_input is not None:
            if len(adsets_input) > 1 and any(
                item.get("isExisting") for item in adsets_input
            ):
                raise CampaignValidationError(
                    "Multiple ad groups require creating new ad sets."
                )
            needs_min_budget = any(not item.get("isExisting") for item in adsets_input)
        else:
            needs_min_budget = not adset.get("isExisting")
        if (
            needs_min_budget
            or (not campaign.get("isExisting") and campaign.get("budgetType") == "CBO")
        ) and account.get("min_daily_budget") is None:
            raise CampaignValidationError(
                "Ad account minimum daily budget is unavailable. Sync the ad account."
            )
        if campaign.get("isExisting"):
            fb_campaign_id = str(campaign.get("fbCampaignId") or "")
            if not re.fullmatch(r"[0-9]+", fb_campaign_id):
                raise CampaignValidationError("Select a valid existing campaign.")
            live = dict(
                Campaign(fb_campaign_id, api=service.api).api_get(
                    fields=[
                        "id",
                        "name",
                        "objective",
                        "account_id",
                        "daily_budget",
                        "lifetime_budget",
                        "status",
                    ]
                )
            )
            if str(live["account_id"]) != payload.ad_account_id.removeprefix("act_"):
                raise CampaignValidationError(
                    "Existing campaign belongs to another ad account."
                )
            campaign["objective"] = live["objective"]
            campaign["budgetType"] = (
                "CBO"
                if live.get("daily_budget") or live.get("lifetime_budget")
                else "ABO"
            )
            campaign_review = live
        else:
            if not campaign.get("name", "").strip():
                raise CampaignValidationError("Campaign Name is required.")
            campaign_review = campaign_params(
                {**campaign, "status": "PAUSED"},
                currency=account.get("currency"),
            )
            if campaign_review.get(
                "daily_budget", int(account.get("min_daily_budget") or 1)
            ) < int(account.get("min_daily_budget") or 1):
                raise CampaignValidationError(
                    "Campaign budget is below the ad account minimum."
                )
            if campaign_review["special_ad_categories"] and not campaign.get(
                "specialAdCategoryCountries"
            ):
                raise CampaignValidationError(
                    "Select countries for the Special Ad Category."
                )
        adsets_review = None
        adsets_by_id = {}
        if adsets_input is not None:
            adsets_review = []
            for raw_item in adsets_input:
                local_id = str(raw_item.get("id") or "").strip()
                if not local_id or local_id in adsets_by_id:
                    raise CampaignValidationError(
                        "Each ad group requires a unique identifier."
                    )
                if raw_item.get("isExisting"):
                    fb_adset_id = str(raw_item.get("fbAdsetId") or "")
                    if not re.fullmatch(r"[0-9]+", fb_adset_id):
                        raise CampaignValidationError("Select a valid existing ad set.")
                    reviewed = dict(
                        AdSet(fb_adset_id, api=service.api).api_get(
                            fields=[
                                "id",
                                "name",
                                "campaign_id",
                                "targeting",
                                "status",
                                "optimization_goal",
                                "promoted_object",
                                "daily_budget",
                                "start_time",
                            ]
                        )
                    )
                    if reviewed["campaign_id"] != campaign.get("fbCampaignId"):
                        raise CampaignValidationError(
                            "Existing ad set belongs to another campaign."
                        )
                else:
                    reviewed = _validate_new_adset(raw_item, campaign, account)
                reviewed_with_id = {**reviewed, "local_id": local_id}
                adsets_review.append(reviewed_with_id)
                adsets_by_id[local_id] = reviewed_with_id
            adset_review = adsets_review[0]
        elif adset.get("isExisting"):
            fb_adset_id = str(adset.get("fbAdsetId") or "")
            if not re.fullmatch(r"[0-9]+", fb_adset_id):
                raise CampaignValidationError("Select a valid existing ad set.")
            adset_review = dict(
                AdSet(fb_adset_id, api=service.api).api_get(
                    fields=[
                        "id",
                        "name",
                        "campaign_id",
                        "targeting",
                        "status",
                        "optimization_goal",
                        "promoted_object",
                        "daily_budget",
                        "start_time",
                    ]
                )
            )
            if adset_review["campaign_id"] != campaign.get("fbCampaignId"):
                raise CampaignValidationError(
                    "Existing ad set belongs to another campaign."
                )
        else:
            adset_review = _validate_new_adset(adset, campaign, account)
        page_id = creative.get("pageId")
        if not page_id or page_id not in {
            item["id"] for item in service.get_pages(payload.ad_account_id)
        }:
            raise CampaignValidationError(
                "Select an accessible Facebook Page for this ad account."
            )
        instagram_id = creative.get("instagramId")
        if instagram_id and instagram_id not in {
            row["id"]
            for row in service.get_instagram_accounts(
                payload.ad_account_id, page_id=page_id
            )
        }:
            raise CampaignValidationError(
                "Select an accessible Instagram account, or leave it on the Facebook Page identity."
            )
        url = urlparse(creative.get("websiteUrl", ""))
        if url.scheme not in ("http", "https") or not url.netloc:
            raise CampaignValidationError("A valid Website URL is required.")
        PreferenceRequest(urlParameters=creative.get("urlParameters", ""))
        groups_by_id = {
            str(group.get("id")): group
            for group in (creative.get("adGroups") or [])
            if isinstance(group, dict) and group.get("id")
        }
        is_manual_groups = creative.get("groupMode") == "manual"
        ads = []
        for ad in payload.adsData:
            if not isinstance(ad.get("name"), str) or not ad["name"].strip():
                raise CampaignValidationError("Every ad needs a name.")
            group_id = ad.get("adGroupId")
            target_adset = None
            if adsets_review is not None:
                if not group_id or str(group_id) not in adsets_by_id:
                    raise CampaignValidationError(
                        "Each ad must belong to a valid ad group."
                    )
                target_adset = adsets_by_id[str(group_id)]
            group_creative = groups_by_id.get(str(group_id)) if group_id else None
            if adsets_review is not None and is_manual_groups:
                if not group_creative:
                    raise CampaignValidationError(
                        "Ad variant references a missing ad group."
                    )
                headlines_source = group_creative.get("headlines")
                bodies_source = group_creative.get("bodies")
                creatives_source = group_creative.get("creatives")
                description_value = group_creative.get("description", "")
            else:
                if (
                    adsets_review is not None
                    and group_creative
                    and isinstance(group_creative.get("creativeIds"), list)
                    and ad.get("creativeId") not in group_creative["creativeIds"]
                ):
                    raise CampaignValidationError(
                        "Ad creative does not belong to the assigned ad group."
                    )
                headlines_source = creative.get("headlines")
                bodies_source = creative.get("bodies")
                creatives_source = creative.get("creatives")
                description_value = creative.get("description", "")
            headline_index = ad.get("headlineIndex")
            body_index = ad.get("bodyIndex")
            if (
                not isinstance(headlines_source, list)
                or not isinstance(bodies_source, list)
                or not isinstance(creatives_source, list)
                or type(headline_index) is not int
                or type(body_index) is not int
                or headline_index < 0
                or body_index < 0
            ):
                raise CampaignValidationError(
                    "Ad variant references missing media or copy."
                )
            try:
                headline, body = (
                    headlines_source[headline_index],
                    bodies_source[body_index],
                )
                media = next(
                    item
                    for item in creatives_source
                    if isinstance(item, dict) and item.get("id") == ad.get("creativeId")
                )
            except (KeyError, IndexError, StopIteration):
                raise CampaignValidationError(
                    "Ad variant references missing media or copy."
                )
            if (
                not isinstance(headline, str)
                or not isinstance(body, str)
                or not headline.strip()
                or not body.strip()
            ):
                raise CampaignValidationError(
                    "Each ad requires a nonempty headline and primary text."
                )
            ad_review = {
                "name": ad["name"],
                "status": "PAUSED",
                "page_id": page_id,
                "instagram_user_id": instagram_id,
                "media": media.get("name"),
                "media_type": media.get("mediaType", "image"),
                "headline": headline,
                "primary_text": body,
                "description": description_value,
                "cta": creative.get("cta", "LEARN_MORE"),
                "website_url": creative["websiteUrl"],
                "url_tags": creative.get("urlParameters", ""),
            }
            if target_adset is not None:
                ad_review["adset_name"] = target_adset["name"]
                ad_review["adset_local_id"] = target_adset["local_id"]
            ads.append(ad_review)
        response_payload = {
            "account": account,
            "campaign": campaign_review,
            "adset": adset_review,
            "ads": ads,
        }
        if adsets_review is not None:
            response_payload["adsets"] = adsets_review
        return response_payload
    except CampaignValidationError as error:
        _capture(error, "campaign_settings.preflight")
        return failure(400, "INVALID_CAMPAIGN", error.user_message)
    except ValueError as error:
        _capture(error, "campaign_settings.preflight")
        return failure(400, "INVALID_CAMPAIGN", "Check the supplied campaign settings.")
    except Exception as error:
        _capture(error, "campaign_settings.preflight")
        return failure(
            502, "FACEBOOK_ERROR", "Facebook preflight failed. Try again later."
        )
