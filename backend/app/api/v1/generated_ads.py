# @moved-to backend/app/slices/creative_studio/routes_generated.py
"""Compatibility shim forwarding legacy generated-ads routes and attributes to app.slices.creative_studio."""

import sys
from types import ModuleType, SimpleNamespace

import app.slices.creative_studio as _studio_slice

_target = _studio_slice.generated_ads_module
router = _target.generated_ads_router


async def generate_image(request, current_user=None, db=None, ctx=None):
    resolved_ctx = ctx if ctx is not None else SimpleNamespace(db=db, workspace_id="default")
    return await _target.generate_image(request, current_user=current_user, ctx=resolved_ctx)


class _ShimModule(ModuleType):
    def __getattr__(self, name: str):
        return getattr(_target, name)

    def __setattr__(self, name: str, value) -> None:
        super().__setattr__(name, value)
        if not name.startswith("__") and name not in {"router", "generate_image"}:
            setattr(_target, name, value)

    def __delattr__(self, name: str) -> None:
        if name in self.__dict__:
            super().__delattr__(name)
        if hasattr(_target, name):
            delattr(_target, name)


_shim = _ShimModule(__name__, __doc__)
_shim.__dict__.update(globals())
sys.modules[__name__] = _shim
