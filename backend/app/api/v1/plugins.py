# @moved-to backend/app/slices/plugins/router.py
"""Forwarding shim for plugin routes moved to the plugins slice."""

import app.slices.plugins as _plugins_slice
from app.core.module_shim import install_module_shim

_target = _plugins_slice.plugins_router_module
router = _plugins_slice.router
worker_router = _plugins_slice.worker_router
install_module_shim(
    __name__, __doc__, _target, {"router": router, "worker_router": worker_router}
)
