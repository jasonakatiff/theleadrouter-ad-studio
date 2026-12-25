"""Google Ads client wrapper: connection loading (with automatic access-token
refresh, mirroring apps/optima/lib/google-ads-client.ts) and GAQL queries for
campaign/ad performance.
"""
from app.telemetry.runtime import capture_exception
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.token_encryption import encrypt_token, decrypt_token
from app.models import GoogleAdsConnection
from app.services.google_ads_oauth import refresh_access_token, GoogleOAuthError

REFRESH_WINDOW = timedelta(minutes=5)
GOOGLE_ADS_RPC_TIMEOUT = 30.0


class GoogleAdsNotConfigured(Exception):
    """Raised when GOOGLE_ADS_CLIENT_ID/SECRET/DEVELOPER_TOKEN aren't set."""


class GoogleAdsConnectionError(Exception):
    """Raised when a connection can't be loaded or its token can't be refreshed."""


def _require_configured() -> None:
    if not settings.google_ads_enabled:
        raise GoogleAdsNotConfigured(
            "Google Ads is not configured on this server. Set GOOGLE_ADS_CLIENT_ID, "
            "GOOGLE_ADS_CLIENT_SECRET, and GOOGLE_ADS_DEVELOPER_TOKEN."
        )


async def get_valid_access_token(
    db: Session,
    connection: GoogleAdsConnection,
    *,
    isolate_commit: bool = False,
) -> str:
    """Return a valid (non-expired) access token for this connection, refreshing
    and persisting a new one if the current one is expired or about to expire."""
    _require_configured()

    now = datetime.now(timezone.utc)
    needs_refresh = (
        connection.access_token_expires_at is None
        or connection.access_token_expires_at - now < REFRESH_WINDOW
        or not connection.encrypted_access_token
    )

    if not needs_refresh:
        try:
            return decrypt_token(connection.encrypted_access_token)
        except ValueError as exc:
            raise GoogleAdsConnectionError(
                "Stored Google Ads access token could not be decrypted; reconnect Google Ads."
            ) from exc

    try:
        refresh_token = decrypt_token(connection.encrypted_refresh_token)
    except ValueError as exc:
        raise GoogleAdsConnectionError(
            "Stored Google Ads refresh token could not be decrypted; reconnect Google Ads."
        ) from exc

    try:
        refreshed = await refresh_access_token(
            refresh_token, settings.GOOGLE_ADS_CLIENT_ID, settings.GOOGLE_ADS_CLIENT_SECRET
        )
    except GoogleOAuthError as exc:
        capture_exception(exc, "google_ads_service.get_valid_access_token")
        # Only deactivate the user's connection when Google explicitly revokes
        # the grant (`invalid_grant`). Transient outages or 5xx responses must
        # not disconnect the user.
        if getattr(exc, "error_code", None) == "invalid_grant":
            connection.is_active = False
            if isolate_commit:
                from app.delivery.mutations import isolated_db_session

                with isolated_db_session(db) as iso:
                    if iso is not None and getattr(connection, "id", None):
                        persisted = iso.get(GoogleAdsConnection, connection.id)
                        if persisted is not None:
                            persisted.is_active = False
                            iso.commit()
            else:
                db.commit()
        raise GoogleAdsConnectionError(str(exc)) from exc

    access_token = refreshed["access_token"]
    expires_in = refreshed.get("expires_in")
    encrypted_access = encrypt_token(access_token)
    expires_at = (
        now + timedelta(seconds=expires_in) if isinstance(expires_in, (int, float)) else None
    )
    connection.encrypted_access_token = encrypted_access
    connection.access_token_expires_at = expires_at
    if isolate_commit:
        from app.delivery.mutations import isolated_db_session

        with isolated_db_session(db) as iso:
            if iso is not None and getattr(connection, "id", None):
                persisted = iso.get(GoogleAdsConnection, connection.id)
                if persisted is not None:
                    persisted.encrypted_access_token = encrypted_access
                    persisted.access_token_expires_at = expires_at
                    iso.commit()
    else:
        db.commit()
    return access_token


def _build_client(refresh_token: str):
    """Build a google.ads.googleads.client.GoogleAdsClient for one connection."""
    _require_configured()
    from google.ads.googleads.client import GoogleAdsClient

    config = {
        "developer_token": settings.GOOGLE_ADS_DEVELOPER_TOKEN,
        "client_id": settings.GOOGLE_ADS_CLIENT_ID,
        "client_secret": settings.GOOGLE_ADS_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "use_proto_plus": True,
    }
    if settings.GOOGLE_ADS_LOGIN_CUSTOMER_ID:
        config["login_customer_id"] = normalize_login_customer_id(settings.GOOGLE_ADS_LOGIN_CUSTOMER_ID)
    return GoogleAdsClient.load_from_dict(config)


def normalize_login_customer_id(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def _list_accessible_customers_sync(refresh_token: str) -> list[str]:
    client = _build_client(refresh_token)
    customer_service = client.get_service("CustomerService")
    response = customer_service.list_accessible_customers(timeout=GOOGLE_ADS_RPC_TIMEOUT)
    return [name.split("/")[-1] for name in response.resource_names]


async def list_accessible_customers(refresh_token: str) -> list[str]:
    """List Google Ads customer IDs accessible to this refresh token."""
    return await run_in_threadpool(_list_accessible_customers_sync, refresh_token)


DATE_PRESET_TO_GAQL = {
    "last_7d": "LAST_7_DAYS",
    "last_14d": "LAST_14_DAYS",
    "last_30d": "LAST_30_DAYS",
    "this_month": "THIS_MONTH",
    "last_month": "LAST_MONTH",
}


def _date_clause(date_preset: str, since: Optional[str], until: Optional[str]) -> str:
    if since and until:
        return f"segments.date BETWEEN '{since}' AND '{until}'"
    gaql_preset = DATE_PRESET_TO_GAQL.get(date_preset, "LAST_30_DAYS")
    return f"segments.date DURING {gaql_preset}"


def _get_campaign_performance_sync(
    refresh_token: str,
    customer_id: str,
    date_preset: str = "last_30d",
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> list[dict]:
    client = _build_client(refresh_token)
    ga_service = client.get_service("GoogleAdsService")

    query = f"""
        SELECT
            campaign.id,
            campaign.name,
            campaign.status,
            campaign.advertising_channel_type,
            metrics.impressions,
            metrics.clicks,
            metrics.cost_micros,
            metrics.conversions,
            metrics.conversions_value
        FROM campaign
        WHERE {_date_clause(date_preset, since, until)}
        ORDER BY metrics.cost_micros DESC
        LIMIT 200
    """

    stream = ga_service.search_stream(
        customer_id=customer_id,
        query=query,
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    campaigns: dict[str, dict] = {}
    for batch in stream:
        for row in batch.results:
            campaign_id = str(row.campaign.id)
            existing = campaigns.setdefault(
                campaign_id,
                {
                    "id": campaign_id,
                    "name": row.campaign.name,
                    "status": row.campaign.status.name,
                    "channel_type": row.campaign.advertising_channel_type.name,
                    "impressions": 0,
                    "clicks": 0,
                    "cost": 0.0,
                    "conversions": 0.0,
                    "conversions_value": 0.0,
                },
            )
            existing["impressions"] += row.metrics.impressions
            existing["clicks"] += row.metrics.clicks
            existing["cost"] += row.metrics.cost_micros / 1_000_000
            existing["conversions"] += row.metrics.conversions
            existing["conversions_value"] += row.metrics.conversions_value

    return list(campaigns.values())


async def get_campaign_performance(
    refresh_token: str,
    customer_id: str,
    date_preset: str = "last_30d",
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> list[dict]:
    """Campaign-level impressions/clicks/cost/conversions via GAQL."""
    return await run_in_threadpool(
        _get_campaign_performance_sync,
        refresh_token,
        customer_id,
        date_preset,
        since,
        until,
    )


def _get_ad_performance_sync(refresh_token: str, customer_id: str, campaign_id: str) -> list[dict]:
    client = _build_client(refresh_token)
    ga_service = client.get_service("GoogleAdsService")

    query = f"""
        SELECT
            ad_group_ad.ad.id,
            ad_group_ad.ad.name,
            ad_group_ad.status,
            metrics.impressions,
            metrics.clicks,
            metrics.cost_micros,
            metrics.conversions
        FROM ad_group_ad
        WHERE campaign.id = {int(campaign_id)}
        AND segments.date DURING LAST_30_DAYS
        LIMIT 200
    """

    stream = ga_service.search_stream(
        customer_id=customer_id,
        query=query,
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    ads: dict[str, dict] = {}
    for batch in stream:
        for row in batch.results:
            ad_id = str(row.ad_group_ad.ad.id)
            existing = ads.setdefault(
                ad_id,
                {
                    "id": ad_id,
                    "name": row.ad_group_ad.ad.name or f"Ad {ad_id}",
                    "status": row.ad_group_ad.status.name,
                    "impressions": 0,
                    "clicks": 0,
                    "cost": 0.0,
                    "conversions": 0.0,
                },
            )
            existing["impressions"] += row.metrics.impressions
            existing["clicks"] += row.metrics.clicks
            existing["cost"] += row.metrics.cost_micros / 1_000_000
            existing["conversions"] += row.metrics.conversions

    return list(ads.values())


async def get_ad_performance(refresh_token: str, customer_id: str, campaign_id: str) -> list[dict]:
    """Ad-level impressions/clicks/cost for one campaign via GAQL."""
    return await run_in_threadpool(
        _get_ad_performance_sync,
        refresh_token,
        customer_id,
        campaign_id,
    )


# --------------------------------------------------------------------------
# Write actions (Sprint 2). Every campaign-creating call defaults to PAUSED —
# matches the safety convention established in Sprint 0 for FacebookService
# (a new campaign must never start spending without an explicit human
# decision to activate it). Callers (the API routes) are responsible for
# enforcing the confirm=true gate before invoking any of these.
# --------------------------------------------------------------------------

def _create_campaign_sync(
    refresh_token: str,
    customer_id: str,
    name: str,
    daily_budget_micros: int,
    keywords: Optional[list[str]] = None,
    contains_eu_political_advertising: bool = False,
) -> dict:
    client = _build_client(refresh_token)
    customer_id = normalize_login_customer_id(customer_id)

    ga_service = client.get_service("GoogleAdsService")
    budget_service = client.get_service("CampaignBudgetService")
    campaign_service = client.get_service("CampaignService")

    temp_budget_resource = budget_service.campaign_budget_path(customer_id, -1)
    temp_campaign_resource = campaign_service.campaign_path(customer_id, -2)

    mutate_operations = []

    budget_mutate_op = client.get_type("MutateOperation")
    budget = budget_mutate_op.campaign_budget_operation.create
    budget.resource_name = temp_budget_resource
    budget.name = f"{name} budget"
    budget.amount_micros = daily_budget_micros
    budget.delivery_method = client.enums.BudgetDeliveryMethodEnum.STANDARD
    budget.explicitly_shared = False
    mutate_operations.append(budget_mutate_op)

    campaign_mutate_op = client.get_type("MutateOperation")
    campaign = campaign_mutate_op.campaign_operation.create
    campaign.resource_name = temp_campaign_resource
    campaign.name = name
    campaign.advertising_channel_type = client.enums.AdvertisingChannelTypeEnum.SEARCH
    campaign.status = client.enums.CampaignStatusEnum.PAUSED
    campaign.campaign_budget = temp_budget_resource
    campaign.contains_eu_political_advertising = (
        client.enums.EuPoliticalAdvertisingStatusEnum.CONTAINS_EU_POLITICAL_ADVERTISING
        if contains_eu_political_advertising
        else client.enums.EuPoliticalAdvertisingStatusEnum.DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING
    )
    campaign.manual_cpc.enhanced_cpc_enabled = False
    campaign.network_settings.target_google_search = True
    campaign.network_settings.target_search_network = True
    campaign.network_settings.target_content_network = False
    campaign.network_settings.target_partner_search_network = False
    mutate_operations.append(campaign_mutate_op)

    clean_keywords = [kw.strip() for kw in (keywords or []) if kw and kw.strip()]
    if clean_keywords:
        ad_group_service = client.get_service("AdGroupService")
        temp_ad_group_resource = ad_group_service.ad_group_path(customer_id, -3)

        ad_group_mutate_op = client.get_type("MutateOperation")
        ad_group = ad_group_mutate_op.ad_group_operation.create
        ad_group.resource_name = temp_ad_group_resource
        ad_group.name = f"{name} - Ad Group 1"
        ad_group.campaign = temp_campaign_resource
        ad_group.status = client.enums.AdGroupStatusEnum.PAUSED
        ad_group.type_ = client.enums.AdGroupTypeEnum.SEARCH_STANDARD
        mutate_operations.append(ad_group_mutate_op)

        for keyword in clean_keywords:
            criterion_mutate_op = client.get_type("MutateOperation")
            criterion = criterion_mutate_op.ad_group_criterion_operation.create
            criterion.ad_group = temp_ad_group_resource
            criterion.status = client.enums.AdGroupCriterionStatusEnum.ENABLED
            criterion.keyword.text = keyword
            criterion.keyword.match_type = client.enums.KeywordMatchTypeEnum.BROAD
            mutate_operations.append(criterion_mutate_op)

    response = ga_service.mutate(
        customer_id=customer_id,
        mutate_operations=mutate_operations,
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    campaign_id = None
    ad_group_id = None
    for result in response.mutate_operation_responses:
        campaign_res = getattr(result, "campaign_result", None)
        if campaign_res and getattr(campaign_res, "resource_name", ""):
            campaign_id = campaign_res.resource_name.split("/")[-1]
        ad_group_res = getattr(result, "ad_group_result", None)
        if ad_group_res and getattr(ad_group_res, "resource_name", ""):
            ad_group_id = ad_group_res.resource_name.split("/")[-1]

    return {"campaign_id": campaign_id, "ad_group_id": ad_group_id, "status": "PAUSED"}


async def create_campaign(
    refresh_token: str,
    customer_id: str,
    name: str,
    daily_budget_micros: int,
    keywords: Optional[list[str]] = None,
    contains_eu_political_advertising: bool = False,
) -> dict:
    """Create a Search campaign with a dedicated budget atomically, PAUSED by default.

    `keywords` (if given) are added as broad-match positive keywords on a
    single ad group in the same atomic GoogleAdsService.mutate request so a
    failure never strands an orphan budget.
    """
    return await run_in_threadpool(
        _create_campaign_sync,
        refresh_token,
        customer_id,
        name,
        daily_budget_micros,
        keywords,
        contains_eu_political_advertising,
    )


def _set_campaign_status_sync(refresh_token: str, customer_id: str, campaign_id: str, status_enum_name: str) -> dict:
    from google.api_core import protobuf_helpers

    client = _build_client(refresh_token)
    customer_id = normalize_login_customer_id(customer_id)
    campaign_service = client.get_service("CampaignService")
    operation = client.get_type("CampaignOperation")
    campaign = operation.update
    campaign.resource_name = campaign_service.campaign_path(customer_id, campaign_id)
    campaign.status = getattr(client.enums.CampaignStatusEnum, status_enum_name)
    client.copy_from(operation.update_mask, protobuf_helpers.field_mask(None, campaign._pb))
    campaign_service.mutate_campaigns(
        customer_id=customer_id,
        operations=[operation],
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    return {"campaign_id": campaign_id, "status": status_enum_name}


async def _set_campaign_status(refresh_token: str, customer_id: str, campaign_id: str, status_enum_name: str) -> dict:
    return await run_in_threadpool(
        _set_campaign_status_sync,
        refresh_token,
        customer_id,
        campaign_id,
        status_enum_name,
    )


async def pause_campaign(refresh_token: str, customer_id: str, campaign_id: str) -> dict:
    return await _set_campaign_status(refresh_token, customer_id, campaign_id, "PAUSED")


async def enable_campaign(refresh_token: str, customer_id: str, campaign_id: str) -> dict:
    return await _set_campaign_status(refresh_token, customer_id, campaign_id, "ENABLED")


def _add_negative_keywords_sync(refresh_token: str, customer_id: str, campaign_id: str, keywords: list[str]) -> dict:
    client = _build_client(refresh_token)
    customer_id = normalize_login_customer_id(customer_id)
    campaign_service = client.get_service("CampaignService")
    campaign_resource_name = campaign_service.campaign_path(customer_id, campaign_id)

    criterion_service = client.get_service("CampaignCriterionService")
    operations = []
    for keyword in keywords:
        operation = client.get_type("CampaignCriterionOperation")
        criterion = operation.create
        criterion.campaign = campaign_resource_name
        criterion.negative = True
        criterion.keyword.text = keyword
        criterion.keyword.match_type = client.enums.KeywordMatchTypeEnum.BROAD
        operations.append(operation)
    if operations:
        criterion_service.mutate_campaign_criteria(
            customer_id=customer_id,
            operations=operations,
            timeout=GOOGLE_ADS_RPC_TIMEOUT,
        )
    return {"campaign_id": campaign_id, "negative_keywords_added": len(keywords)}


async def add_negative_keywords(refresh_token: str, customer_id: str, campaign_id: str, keywords: list[str]) -> dict:
    """Add campaign-level negative keywords (applies to the whole campaign,
    not a single ad group)."""
    return await run_in_threadpool(
        _add_negative_keywords_sync,
        refresh_token,
        customer_id,
        campaign_id,
        keywords,
    )


def _get_campaign_budget_sync(refresh_token: str, customer_id: str, campaign_id: str) -> dict:
    client = _build_client(refresh_token)
    customer_id = normalize_login_customer_id(customer_id)
    ga_service = client.get_service("GoogleAdsService")
    safe_campaign_id = int(str(campaign_id).strip())
    query = (
        "SELECT campaign.id, campaign_budget.resource_name, campaign_budget.amount_micros, "
        "campaign_budget.explicitly_shared, campaign_budget.period, campaign_budget.total_amount_micros "
        f"FROM campaign WHERE campaign.id = {safe_campaign_id} LIMIT 1"
    )
    stream = ga_service.search_stream(
        customer_id=customer_id,
        query=query,
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    for batch in stream:
        for row in batch.results:
            budget = row.campaign_budget
            raw_period = getattr(budget, "period", None)
            if raw_period is None:
                period_name = "DAILY"
            elif hasattr(raw_period, "name"):
                period_name = str(raw_period.name).upper()
            else:
                period_name = str(raw_period).upper()
            raw_total = getattr(budget, "total_amount_micros", None)
            return {
                "campaign_id": str(row.campaign.id),
                "budget_resource_name": budget.resource_name,
                "daily_budget_micros": int(budget.amount_micros),
                "explicitly_shared": bool(getattr(budget, "explicitly_shared", False)),
                "period": period_name,
                "total_amount_micros": int(raw_total) if raw_total is not None else 0,
            }
    raise GoogleAdsConnectionError(f"Google Ads campaign {campaign_id} was not found.")


async def get_campaign_budget(refresh_token: str, customer_id: str, campaign_id: str) -> dict:
    """Fetch the campaign's budget resource name, sharing/period metadata, and current daily amount in micros."""
    return await run_in_threadpool(
        _get_campaign_budget_sync,
        refresh_token,
        customer_id,
        campaign_id,
    )


def _update_campaign_budget_sync(
    refresh_token: str,
    customer_id: str,
    budget_resource_name: str,
    daily_budget_micros: int,
) -> dict:
    from google.api_core import protobuf_helpers

    client = _build_client(refresh_token)
    customer_id = normalize_login_customer_id(customer_id)
    budget_service = client.get_service("CampaignBudgetService")
    operation = client.get_type("CampaignBudgetOperation")
    budget = operation.update
    budget.resource_name = budget_resource_name
    budget.amount_micros = int(daily_budget_micros)
    client.copy_from(operation.update_mask, protobuf_helpers.field_mask(None, budget._pb))
    budget_service.mutate_campaign_budgets(
        customer_id=customer_id,
        operations=[operation],
        timeout=GOOGLE_ADS_RPC_TIMEOUT,
    )
    return {
        "budget_resource_name": budget_resource_name,
        "daily_budget_micros": int(daily_budget_micros),
    }


async def update_campaign_budget(
    refresh_token: str,
    customer_id: str,
    budget_resource_name: str,
    daily_budget_micros: int,
) -> dict:
    """Update a Google Ads campaign budget in integer micros."""
    return await run_in_threadpool(
        _update_campaign_budget_sync,
        refresh_token,
        customer_id,
        budget_resource_name,
        daily_budget_micros,
    )
