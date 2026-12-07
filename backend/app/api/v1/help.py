# @moved-to backend/app/slices/platform/help_routes.py
"""Forwarding shim for platform public documentation routes."""

from app.slices.platform import (
    DOCS,
    available_docs,
    download_bundle,
    endpoint_index,
    help_router as router,
    list_docs,
    read_doc,
)

__all__ = [
    "router",
    "DOCS",
    "available_docs",
    "list_docs",
    "read_doc",
    "endpoint_index",
    "download_bundle",
]
