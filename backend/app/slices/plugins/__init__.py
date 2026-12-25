"""Public front door for the plugins vertical slice."""

from __future__ import annotations

import importlib
from typing import Any

from .models import (
    PluginInstallation,
    PluginRun,
    generate_uuid,
    new_id,
)
from .state_machine import (
    InvalidPluginRunTransitionError,
    PENDING_PLUGIN_RUN_STATES,
    PLUGIN_RUN_STATES,
    PLUGIN_RUN_TRANSITIONS,
    TERMINAL_PLUGIN_RUN_STATES,
    assert_plugin_run_transition,
    can_transition_plugin_run,
    transition_plugin_run,
)

__all__ = [
    "InvalidPluginRunTransitionError",
    "PENDING_PLUGIN_RUN_STATES",
    "PLUGIN_RUN_STATES",
    "PLUGIN_RUN_TRANSITIONS",
    "PluginInstallation",
    "PluginRun",
    "TERMINAL_PLUGIN_RUN_STATES",
    "assert_plugin_run_transition",
    "can_transition_plugin_run",
    "generate_uuid",
    "new_id",
    "plugins_router_module",
    "router",
    "transition_plugin_run",
    "worker_router",
]


def __getattr__(name: str) -> Any:
    if name in {"router", "worker_router", "plugins_router_module"}:
        mod = importlib.import_module(".router", __name__)
        globals()["plugins_router_module"] = mod
        globals()["router"] = mod.router
        globals()["worker_router"] = mod.worker_router
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
