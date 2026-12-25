# @moved-to backend/app/slices/analytics/routes_overview.py
"""Compatibility shim forwarding legacy overview routes and attributes to app.slices.analytics."""

import app.slices.analytics as _analytics_slice
from app.core.module_shim import install_module_shim

_target = _analytics_slice.overview_module
router = _target.overview_router
install_module_shim(__name__, __doc__, _target, {"router": router})
