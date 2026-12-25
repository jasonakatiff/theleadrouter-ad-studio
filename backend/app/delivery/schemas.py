from typing import Literal, Optional
from uuid import UUID
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from app.delivery.config import DEFAULTS


class DeliveryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    min_interval_seconds: int = Field(default=2, ge=1, le=3600)
    max_posts: int = Field(default=30, ge=1, le=10000)
    window_seconds: int = Field(default=60, ge=1, le=86400)
    max_post_retries: int = Field(default=3, ge=0, le=10)
    max_read_retries: int = Field(default=3, ge=0, le=10)
    status_interval_seconds: int = Field(default=300, ge=60, le=86400)
    performance_interval_seconds: int = Field(
        default=DEFAULTS["performance_interval_seconds"], ge=60, le=86400
    )
    stable_status_interval_seconds: int = Field(
        default=DEFAULTS["stable_status_interval_seconds"], ge=60, le=86400
    )
    lookback_days: int = Field(default=DEFAULTS["lookback_days"], ge=1, le=90)
    reconcile_days: int = Field(default=DEFAULTS["reconcile_days"], ge=1, le=90)
    reconcile_interval_hours: int = Field(
        default=DEFAULTS["reconcile_interval_hours"], ge=1, le=168
    )
    metadata_cache_hours: int = Field(
        default=DEFAULTS["metadata_cache_hours"], ge=1, le=168
    )
    api_requests_per_minute: int = Field(
        default=DEFAULTS["api_requests_per_minute"], ge=1, le=10000
    )
    import_requests_per_minute: int = Field(
        default=DEFAULTS["import_requests_per_minute"], ge=1, le=10000
    )
    account_requests_per_minute: int = Field(
        default=DEFAULTS["account_requests_per_minute"], ge=1, le=10000
    )
    api_daily_request_limit: int = Field(
        default=DEFAULTS["api_daily_request_limit"], ge=1, le=1000000
    )
    api_max_concurrency: int = Field(
        default=DEFAULTS["api_max_concurrency"], ge=1, le=10
    )
    api_usage_pause_percent: int = Field(
        default=DEFAULTS["api_usage_pause_percent"], ge=10, le=95
    )
    async_poll_seconds: int = Field(
        default=DEFAULTS["async_poll_seconds"], ge=15, le=300
    )
    paused: bool = False
    imports_enabled: bool = True

    @model_validator(mode="after")
    def consistent_limits(self):
        if self.import_requests_per_minute > self.api_requests_per_minute:
            raise ValueError("Import allowance cannot exceed the shared request limit")
        if self.reconcile_days < self.lookback_days:
            raise ValueError("Correction window must cover the recent reporting window")
        if self.stable_status_interval_seconds < self.status_interval_seconds:
            raise ValueError("Stable ads cannot refresh more frequently than new ads")
        return self


class LaunchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_key: str = Field(min_length=1, max_length=160)
    account_id: str = Field(pattern=r"^(act_)?[0-9]+$")
    name: str = Field(min_length=1, max_length=160)
    local_adset_id: str = Field(min_length=1, max_length=160)
    page_id: str = Field(pattern=r"^[0-9]+$")
    media_url: HttpUrl
    media_type: Literal["image", "video"]
    thumbnail_url: Optional[HttpUrl] = None
    primary_text: str = Field(max_length=10000)
    headline: str = Field(max_length=1000)
    description: str = Field(default="", max_length=1000)
    website_url: HttpUrl
    cta: str = Field(default="LEARN_MORE", pattern=r"^[A-Z_]{1,50}$")
    status: Literal["ACTIVE", "PAUSED"] = "PAUSED"
    resume_creative_id: Optional[str] = Field(default=None, pattern=r"^[0-9]+$")
    instagram_user_id: Optional[str] = Field(default=None, pattern=r"^[0-9]+$")
    url_tags: str = Field(default="", max_length=2000)
    generated_ad_id: Optional[str] = None
    creative_asset_id: Optional[str] = Field(default=None, min_length=1, max_length=160)

    @field_validator("media_url", "thumbnail_url", "website_url")
    @classmethod
    def no_url_credentials(cls, value):
        if value and (value.username or value.password):
            raise ValueError("URLs cannot contain credentials")
        return value

    @field_validator("account_id")
    @classmethod
    def normalize_account(cls, value):
        return value if value.startswith("act_") else "act_" + value


class AdRequest(BaseModel):
    # Legacy callers include wizard-only fields; only these values reach Meta.
    name: str = Field(min_length=1, max_length=160)
    adset_id: str = Field(pattern=r"^[0-9]+$")
    creative_id: str = Field(pattern=r"^[0-9]+$")
    status: Literal["ACTIVE", "PAUSED"] = "PAUSED"


class ReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fb_ad_id: str = Field(pattern=r"^[0-9]+$")


class ResolveEarlyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["retry", "abandon"]


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    failure_id: UUID


REPORT_VIEW_COLUMNS = {
    "delivery",
    "report_date",
    "results",
    "cost_per_result",
    "spend",
    "impressions",
    "cpm",
    "clicks",
    "ctr",
    "cpc",
    "outbound_clicks",
    "outbound_ctr",
    "cost_per_outbound_click",
    "cvr",
    "roas",
    "conversion_value",
    "video_3s_views",
    "hook_rate",
    "thruplays",
    "hold_rate",
    "cost_per_thruplay",
    "video_p25",
    "video_p50",
    "video_p75",
    "video_p95",
    "video_p100",
    "video_avg_watch_seconds",
    "engagements",
    "engagement_rate",
    "quality_ranking",
    "engagement_rate_ranking",
    "conversion_rate_ranking",
    "meta_visual_style",
    "meta_messaging_angle",
    "meta_talent_type",
    "meta_lighting",
    "meta_creator",
    "imported_at",
}


class ReportViewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    columns: list[str] = Field(min_length=1, max_length=38)
    days: Literal[7, 14, 28, 30, 90] = 7
    group_by: Literal["ad", "daily"] = "ad"
    sort_by: str = Field(default="spend", min_length=1, max_length=40)
    sort_dir: Literal["asc", "desc"] = "desc"
    status_filter: Literal["all", "active", "paused", "pending", "issues"] = "all"
    conversion_event: Literal[
        "offsite_conversion.fb_pixel_lead",
        "offsite_conversion.fb_pixel_purchase",
        "lead",
        "purchase",
    ] = "offsite_conversion.fb_pixel_lead"
    is_default: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("View name is required")
        return cleaned

    @field_validator("columns")
    @classmethod
    def valid_columns(cls, value):
        seen = set()
        deduped = []
        for col in value:
            if col not in REPORT_VIEW_COLUMNS:
                raise ValueError(f"Unsupported report column: {col}")
            if col not in seen:
                seen.add(col)
                deduped.append(col)
        if not deduped:
            raise ValueError("Select at least one column")
        return deduped

    @field_validator("sort_by")
    @classmethod
    def valid_sort(cls, value):
        if value != "name" and value not in REPORT_VIEW_COLUMNS:
            raise ValueError(f"Unsupported sort column: {value}")
        return value


def _clean_nonempty(value: str, label: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError(f"{label} is required")
    return cleaned


def _normalize_account_id(value: str) -> str:
    cleaned = value.strip()
    digits = cleaned[4:] if cleaned.startswith("act_") else cleaned
    if not digits.isdigit() or len(digits) > 32:
        raise ValueError("Invalid Meta account_id")
    return f"act_{digits}"


def _numeric_id(value: str) -> str:
    cleaned = value.strip()
    if not cleaned.isdigit() or len(cleaned) > 32:
        raise ValueError("Expected numeric Meta ID")
    return cleaned


def _canonical_uuid(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("creative_asset_id cannot be blank; pass null to unlink")
    try:
        return str(UUID(cleaned))
    except ValueError:
        raise ValueError("creative_asset_id must be a valid UUID") from None


MAX_BUDGET_MINOR = 9_223_372_036_854_775_807


class MetaStatusMutationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(min_length=1, max_length=40)
    status: Literal["ACTIVE", "PAUSED"]
    request_key: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("account_id")
    @classmethod
    def valid_account(cls, value):
        return _normalize_account_id(value)

    @field_validator("request_key")
    @classmethod
    def valid_request_key(cls, value):
        return _clean_nonempty(value, "request_key")

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        return _clean_nonempty(value, "reason")


class MetaBudgetMutationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(min_length=1, max_length=40)
    daily_budget_minor: StrictInt = Field(gt=0, le=MAX_BUDGET_MINOR)
    request_key: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=500)
    confirm_large_delta: StrictBool = False

    @field_validator("account_id")
    @classmethod
    def valid_account(cls, value):
        return _normalize_account_id(value)

    @field_validator("request_key")
    @classmethod
    def valid_request_key(cls, value):
        return _clean_nonempty(value, "request_key")

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        return _clean_nonempty(value, "reason")


class AdoptManagedAdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(min_length=1, max_length=40)
    fb_ad_id: str = Field(min_length=1, max_length=32)
    creative_asset_id: Optional[str] = Field(default=None, min_length=1, max_length=160)

    @field_validator("account_id")
    @classmethod
    def valid_account(cls, value):
        return _normalize_account_id(value)

    @field_validator("fb_ad_id")
    @classmethod
    def valid_fb_ad_id(cls, value):
        return _numeric_id(value)

    @field_validator("creative_asset_id")
    @classmethod
    def valid_creative_asset_id(cls, value):
        return _canonical_uuid(value)


class ManagedAdCreativeLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    creative_asset_id: Optional[str] = Field(..., max_length=160)
    expected_revision: StrictInt = Field(ge=0)

    @field_validator("creative_asset_id")
    @classmethod
    def valid_creative_asset_id(cls, value):
        return _canonical_uuid(value)
