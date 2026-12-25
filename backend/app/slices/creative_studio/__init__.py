"""Public front door for the creative_studio vertical slice."""

from __future__ import annotations

from typing import Any

from .models import (
    AdStyle,
    CreativeAsset,
    CreativeEvent,
    GeneratedAd,
    Prompt,
    WinningAd,
    generate_uuid,
    new_id,
)

__all__ = [
    "AdStyle",
    "AdStyleCreate",
    "AdStyleResponse",
    "AdStyleUpdate",
    "BatchSaveRequest",
    "CopyGenerationRequest",
    "CreativeAsset",
    "CreativeEvent",
    "FieldRegenerationRequest",
    "GeneratedAd",
    "GeneratedAdCreate",
    "ImageGenerationRequest",
    "MEDIA_TYPES",
    "Prompt",
    "PromptCreate",
    "PromptResponse",
    "PromptUpdate",
    "UPLOAD_DIR",
    "WinningAd",
    "ad_remix_router",
    "ad_styles_router",
    "asset_json",
    "build_comprehensive_prompt",
    "copy_generation_router",
    "creative_now",
    "creatives_module",
    "creatives_router",
    "download_and_save_image",
    "fal_client",
    "generate_copy",
    "generate_uuid",
    "generated_ads_module",
    "generated_ads_router",
    "get_asset",
    "get_fal_aspect_ratio",
    "group_suggestions",
    "lock_asset",
    "new_id",
    "prompts_router",
    "record_creative_event",
    "regenerate_field",
    "register_generated_asset",
    "snapshot_creative_asset",
    "store_upload",
    "templates_router",
]

_SERVICE_ATTRS = {
    "creative_now",
    "lock_asset",
    "record_creative_event",
    "register_generated_asset",
    "snapshot_creative_asset",
}
_CREATIVES_ROUTE_ATTRS = {
    "MEDIA_TYPES",
    "asset_json",
    "creatives_router",
    "get_asset",
    "group_suggestions",
    "store_upload",
}
_GENERATED_ROUTE_ATTRS = {
    "BatchSaveRequest",
    "GeneratedAdCreate",
    "ImageGenerationRequest",
    "build_comprehensive_prompt",
    "download_and_save_image",
    "fal_client",
    "generated_ads_router",
    "get_fal_aspect_ratio",
}
_STUDIO_ROUTE_ATTRS = {
    "AdStyleCreate",
    "AdStyleResponse",
    "AdStyleUpdate",
    "CopyGenerationRequest",
    "FieldRegenerationRequest",
    "PromptCreate",
    "PromptResponse",
    "PromptUpdate",
    "UPLOAD_DIR",
    "ad_remix_router",
    "ad_styles_router",
    "copy_generation_router",
    "generate_copy",
    "prompts_router",
    "regenerate_field",
    "templates_router",
}


def __getattr__(name: str) -> Any:
    if name in _SERVICE_ATTRS:
        from . import service as mod
    elif name in _CREATIVES_ROUTE_ATTRS:
        from . import routes_creatives as mod
    elif name == "creatives_module":
        from . import routes_creatives as mod

        globals()[name] = mod
        return mod
    elif name in _GENERATED_ROUTE_ATTRS:
        from . import routes_generated as mod
    elif name == "generated_ads_module":
        from . import routes_generated as mod

        globals()[name] = mod
        return mod
    elif name in _STUDIO_ROUTE_ATTRS:
        from . import routes_studio as mod
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(mod, name)
    globals()[name] = value
    return value
