# @moved-to backend/app/slices/connections/leadrouter_router.py
"""Forwarding shim for LeadRouter routes moved to the connections slice."""

import app.slices.connections as _connections_slice
from app.core.module_shim import install_module_shim

_target = _connections_slice.leadrouter_module
router = _target.router
install_module_shim(__name__, __doc__, _target, {"router": router})
