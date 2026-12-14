"""Public front door for the telemetry vertical slice."""

from importlib import import_module

from .models import (
    FeedbackSubmission,
    TelemetryEvent,
    generate_uuid,
    new_id,
)

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "router": ("router", "router"),
    "telemetry_router": ("router", "router"),
    "TelemetryRoute": ("router", "TelemetryRoute"),
    "api_key_header": ("router", "api_key_header"),
    "bearer": ("router", "bearer"),
    "principal": ("router", "principal"),
    "reader": ("router", "reader"),
    "StrictModel": ("router", "StrictModel"),
    "ClientEvent": ("router", "ClientEvent"),
    "ClientBatch": ("router", "ClientBatch"),
    "FeedbackCreate": ("router", "FeedbackCreate"),
    "capabilities": ("router", "capabilities"),
    "events": ("router", "events"),
    "trace": ("router", "trace"),
    "errors": ("router", "errors"),
    "metrics": ("router", "metrics"),
    "health": ("router", "health"),
    "client_events": ("router", "client_events"),
    "feedback": ("router", "feedback"),
    "fail": ("service", "fail"),
    "limit_rate": ("service", "limit_rate"),
    "reset_rate_limits": ("service", "reset_rate_limits"),
    "require_admin": ("service", "require_admin"),
    "page": ("service", "page"),
    "event_data": ("service", "event_data"),
    "time_window": ("service", "time_window"),
    "safe_page": ("service", "safe_page"),
    "_rates": ("service", "_rates"),
    "_rate_lock": ("service", "_rate_lock"),
}

__all__ = [
    "TelemetryEvent",
    "FeedbackSubmission",
    "generate_uuid",
    "new_id",
    *_LAZY_EXPORTS.keys(),
]


def __getattr__(name: str):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    mod = import_module(f".{module_name}", __name__)
    value = getattr(mod, attr_name)
    if module_name == "router":
        api_router = getattr(mod, "router")
        globals()["router"] = api_router
        globals()["telemetry_router"] = api_router
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
