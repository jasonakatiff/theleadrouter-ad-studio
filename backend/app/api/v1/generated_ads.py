# @moved-to backend/app/slices/creative_studio/routes_generated.py
"""Compatibility shim forwarding legacy generated-ads routes to app.slices.creative_studio."""

import httpx

from app.core.config import settings
from app.slices.creative_studio import (
    BatchSaveRequest,
    GeneratedAdCreate,
    ImageGenerationRequest,
    build_comprehensive_prompt,
    download_and_save_image,
    fal_client,
    generated_ads_router as router,
    get_fal_aspect_ratio,
)
from app.telemetry.runtime import capture_exception

__all__ = [
    "BatchSaveRequest",
    "GeneratedAdCreate",
    "ImageGenerationRequest",
    "build_comprehensive_prompt",
    "capture_exception",
    "download_and_save_image",
    "fal_client",
    "get_fal_aspect_ratio",
    "httpx",
    "router",
    "settings",
]
