# @moved-to backend/app/slices/connections/tiktok_ads_router.py
"""Forwarding shim for TikTok Ads routes moved to the connections slice."""

import app.slices.connections as _connections_slice
from app.core.module_shim import install_module_shim

_target = _connections_slice.tiktok_ads_module
router = _target.router
install_module_shim(__name__, __doc__, _target, {"router": router})
