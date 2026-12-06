# @moved-to backend/app/slices/delivery/routes_settings.py
"""Compatibility shim forwarding legacy campaign settings routes to app.slices.delivery."""

from app.slices.delivery import (
    PreferenceRequest,
    PreflightRequest,
    PresetRequest,
    SettingsRoute,
    campaign_settings_router as router,
    failure,
    preflight,
    preset_json,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "PreferenceRequest",
    "PreflightRequest",
    "PresetRequest",
    "SettingsRoute",
    "capture_exception",
    "failure",
    "preflight",
    "preset_json",
    "router",
]
