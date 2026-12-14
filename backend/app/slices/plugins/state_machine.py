"""State machine enforcing legal PluginRun status transitions."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

PLUGIN_RUN_STATES: Sequence[str] = (
    "queued",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "expired",
)
PENDING_PLUGIN_RUN_STATES: Sequence[str] = ("queued", "running")
TERMINAL_PLUGIN_RUN_STATES: Sequence[str] = (
    "succeeded",
    "failed",
    "cancelled",
    "expired",
)

PLUGIN_RUN_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "expired"}),
    "running": frozenset({"succeeded", "failed", "cancelled", "expired"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
    "expired": frozenset(),
}


class InvalidPluginRunTransitionError(ValueError):
    """Raised when attempting an illegal PluginRun state transition."""

    def __init__(self, current_status: str, next_status: str) -> None:
        self.current_status = current_status
        self.next_status = next_status
        super().__init__(
            f"Illegal plugin_run transition from {current_status!r} to {next_status!r}"
        )


def can_transition_plugin_run(current_status: str, next_status: str) -> bool:
    """Return True when transitioning from current_status to next_status is legal."""
    allowed = PLUGIN_RUN_TRANSITIONS.get(current_status)
    if allowed is None:
        return False
    return next_status in allowed


def assert_plugin_run_transition(current_status: str, next_status: str) -> str:
    """Validate a PluginRun transition and return next_status, or raise InvalidPluginRunTransitionError."""
    if not can_transition_plugin_run(current_status, next_status):
        raise InvalidPluginRunTransitionError(current_status, next_status)
    return next_status


def transition_plugin_run(run: Any, next_status: str) -> str:
    """Validate and apply a status transition on a PluginRun instance."""
    validated = assert_plugin_run_transition(str(run.status), next_status)
    run.status = validated
    return validated
