# @moved-to backend/app/slices/plugins/router.py
"""Forwarding shim for plugin routes moved to the plugins slice."""

import sys
from types import ModuleType

import app.slices.plugins as _plugins_slice

_target = _plugins_slice.plugins_router_module
router = _plugins_slice.router
worker_router = _plugins_slice.worker_router


class _ShimModule(ModuleType):
    def __getattr__(self, name: str):
        return getattr(_target, name)

    def __setattr__(self, name: str, value) -> None:
        super().__setattr__(name, value)
        if not name.startswith("__"):
            setattr(_target, name, value)

    def __delattr__(self, name: str) -> None:
        if name in self.__dict__:
            super().__delattr__(name)
        if hasattr(_target, name):
            delattr(_target, name)


_shim = _ShimModule(__name__, __doc__)
_shim.__dict__.update(globals())
sys.modules[__name__] = _shim
