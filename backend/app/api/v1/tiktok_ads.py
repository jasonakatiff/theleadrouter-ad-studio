# @moved-to backend/app/slices/connections/tiktok_ads_router.py
"""Forwarding shim for TikTok Ads routes moved to the connections slice."""

import sys
from types import ModuleType

import app.slices.connections as _connections_slice

_target = _connections_slice.tiktok_ads_module
router = _target.router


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
