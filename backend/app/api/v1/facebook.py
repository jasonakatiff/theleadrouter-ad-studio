# @moved-to backend/app/slices/delivery/routes_facebook.py
"""Compatibility shim forwarding legacy Facebook routes and attributes to app.slices.delivery."""

import app.slices.delivery as _delivery_slice
from app.core.module_shim import install_module_shim

_target = _delivery_slice.facebook_module
router = _target.facebook_router
install_module_shim(__name__, __doc__, _target, {"router": router})
