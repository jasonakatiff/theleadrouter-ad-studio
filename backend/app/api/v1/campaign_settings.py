# @moved-to backend/app/slices/delivery/routes_settings.py
"""Compatibility shim forwarding legacy campaign settings routes and attributes to app.slices.delivery."""

import app.slices.delivery as _delivery_slice
from app.core.module_shim import install_module_shim

_target = _delivery_slice.campaign_settings_module
router = _target.campaign_settings_router
install_module_shim(__name__, __doc__, _target, {"router": router})
