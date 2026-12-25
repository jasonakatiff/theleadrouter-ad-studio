"""Public front door for the delivery vertical slice."""

from __future__ import annotations

from typing import Any

from .models import (
    AdInsight,
    ApiCooldown,
    ApiRequest,
    CampaignPreference,
    CampaignPreset,
    DeliveryJob,
    DeliveryMutation,
    DeliveryNotification,
    DeliveryPostAttempt,
    DeliverySettings,
    DeliverySync,
    FacebookAd,
    FacebookAdSet,
    FacebookCampaign,
    ManagedAd,
    ProviderCache,
    StagedInsight,
    generate_uuid,
    new_id,
)

__all__ = [
    "AdInsight",
    "ApiCooldown",
    "ApiRequest",
    "CampaignPreference",
    "CampaignPreset",
    "DELIVERY_JOB_STATUSES",
    "DELIVERY_JOB_TRANSITIONS",
    "DeliveryJob",
    "DeliveryMutation",
    "DeliveryNotification",
    "DeliveryPostAttempt",
    "DeliveryRoute",
    "DeliverySettings",
    "DeliverySync",
    "FacebookAd",
    "FacebookAdSet",
    "FacebookCampaign",
    "InvalidDeliveryTransitionError",
    "ManagedAd",
    "PROVIDER",
    "PreferenceRequest",
    "PreflightRequest",
    "PresetRequest",
    "ProviderCache",
    "SelectMetaAccountRequest",
    "SettingsRoute",
    "StagedInsight",
    "_load_report_views",
    "_save_report_views",
    "campaign_settings_module",
    "campaign_settings_router",
    "can_transition_delivery_job",
    "cancel_delivery_job",
    "delivery_report_bounds_utc",
    "delivery_router",
    "enqueue_delivery_job",
    "facebook_module",
    "facebook_router",
    "failure",
    "generate_uuid",
    "get_facebook_service",
    "job_json",
    "new_id",
    "owned_workspace_job",
    "page",
    "persist_workspace_ad",
    "preflight",
    "preset_json",
    "problem",
    "raise_if_budget_busy",
    "retry_delivery_job",
    "transition_delivery_job",
    "validate_budget_minor",
    "validate_delivery_job_transition",
    "visible_workspace_jobs",
    "visible_workspace_notifications",
]

_STATE_MACHINE_ATTRS = {
    "DELIVERY_JOB_STATUSES",
    "DELIVERY_JOB_TRANSITIONS",
    "InvalidDeliveryTransitionError",
    "can_transition_delivery_job",
    "delivery_report_bounds_utc",
    "transition_delivery_job",
    "validate_budget_minor",
    "validate_delivery_job_transition",
}
_SERVICE_ATTRS = {
    "cancel_delivery_job",
    "enqueue_delivery_job",
    "persist_workspace_ad",
    "retry_delivery_job",
    "visible_workspace_jobs",
    "visible_workspace_notifications",
}
_HTTP_ROUTE_ATTRS = {
    "DeliveryRoute",
    "_load_report_views",
    "_save_report_views",
    "delivery_router",
    "job_json",
    "owned_workspace_job",
    "page",
    "problem",
}
_SETTINGS_ROUTE_ATTRS = {
    "PreferenceRequest",
    "PreflightRequest",
    "PresetRequest",
    "SettingsRoute",
    "campaign_settings_router",
    "failure",
    "preflight",
    "preset_json",
}
_FACEBOOK_ROUTE_ATTRS = {
    "PROVIDER",
    "SelectMetaAccountRequest",
    "facebook_router",
    "get_facebook_service",
    "raise_if_budget_busy",
}


def __getattr__(name: str) -> Any:
    if name in _STATE_MACHINE_ATTRS:
        from . import state_machine as mod
    elif name in _SERVICE_ATTRS:
        from . import service as mod
    elif name in _HTTP_ROUTE_ATTRS:
        from . import routes_http as mod
    elif name in _SETTINGS_ROUTE_ATTRS:
        from . import routes_settings as mod
    elif name in _FACEBOOK_ROUTE_ATTRS:
        from . import routes_facebook as mod
    elif name == "facebook_module":
        from . import routes_facebook as mod

        globals()[name] = mod
        return mod
    elif name == "campaign_settings_module":
        from . import routes_settings as mod

        globals()[name] = mod
        return mod
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(mod, name)
    globals()[name] = value
    return value
