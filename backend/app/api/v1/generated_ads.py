# @moved-to backend/app/slices/creative_studio/routes_generated.py
"""Compatibility shim forwarding legacy generated-ads routes and attributes to app.slices.creative_studio."""

from types import SimpleNamespace

import app.slices.creative_studio as _studio_slice
from app.core.module_shim import install_module_shim

_target = _studio_slice.generated_ads_module
router = _target.generated_ads_router


async def generate_image(request, current_user=None, db=None, ctx=None):
    resolved_ctx = (
        ctx if ctx is not None else SimpleNamespace(db=db, workspace_id="default")
    )
    return await _target.generate_image(
        request, current_user=current_user, ctx=resolved_ctx
    )


install_module_shim(
    __name__,
    __doc__,
    _target,
    {"router": router, "generate_image": generate_image},
)
