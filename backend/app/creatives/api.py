# @moved-to backend/app/slices/creative_studio/routes_creatives.py
"""Compatibility shim forwarding legacy creative library routes and attributes to app.slices.creative_studio."""

import sys
from types import ModuleType

import app.slices.creative_studio as _creative_slice

_target = _creative_slice.creatives_module
router = _target.creatives_router


class _ShimModule(ModuleType):
    def __getattr__(self, name: str):
        return getattr(_target, name)

    def __setattr__(self, name: str, value) -> None:
        super().__setattr__(name, value)
        if not name.startswith("__") and name != "router":
            setattr(_target, name, value)

    def __delattr__(self, name: str) -> None:
        if name in self.__dict__:
            super().__delattr__(name)
        if hasattr(_target, name):
            delattr(_target, name)


_shim = _ShimModule(__name__, __doc__)
_shim.__dict__.update(globals())
sys.modules[__name__] = _shim
