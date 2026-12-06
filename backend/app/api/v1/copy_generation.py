# @moved-to backend/app/slices/creative_studio/routes_studio.py
"""Compatibility shim forwarding legacy copy-generation routes to app.slices.creative_studio."""

from app.services.generation_provider import generate_gemini_text
from app.services.provider_settings import require_provider_key
from app.slices.creative_studio import (
    CopyGenerationRequest,
    FieldRegenerationRequest,
    copy_generation_router as router,
    generate_copy,
    regenerate_field,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "CopyGenerationRequest",
    "FieldRegenerationRequest",
    "capture_exception",
    "generate_copy",
    "generate_gemini_text",
    "regenerate_field",
    "require_provider_key",
    "router",
]
