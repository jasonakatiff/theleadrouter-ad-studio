# @moved-to backend/app/slices/connections/google_ads_router.py
"""Forwarding shim for Google Ads routes moved to the connections slice."""

import app.slices.connections as _connections_slice
from app.core.module_shim import install_module_shim

_target = _connections_slice.google_ads_module
router = _target.router
install_module_shim(__name__, __doc__, _target, {"router": router})
