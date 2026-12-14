# @moved-to backend/app/slices/creative_studio/routes_studio.py
"""Compatibility shim forwarding legacy prompt routes to app.slices.creative_studio."""

from app.slices.creative_studio import (
    PromptCreate,
    PromptResponse,
    PromptUpdate,
    prompts_router as router,
)

__all__ = ["PromptCreate", "PromptResponse", "PromptUpdate", "router"]
