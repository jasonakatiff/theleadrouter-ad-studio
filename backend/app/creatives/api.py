# @moved-to backend/app/slices/creative_studio/routes_creatives.py
"""Compatibility shim forwarding legacy creative library routes and attributes to app.slices.creative_studio."""

import app.slices.creative_studio as _creative_slice
from app.core.module_shim import install_module_shim

_target = _creative_slice.creatives_module
router = _target.creatives_router
install_module_shim(__name__, __doc__, _target, {"router": router})
