# @moved-to backend/app/slices/delivery/routes_facebook.py
"""Compatibility shim forwarding legacy Facebook routes and attributes to app.slices.delivery."""

import sys
from types import ModuleType

import app.slices.delivery as _delivery_slice

_target = _delivery_slice.facebook_module
router = _target.facebook_router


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
