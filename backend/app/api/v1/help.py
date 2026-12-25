# @moved-to backend/app/slices/platform/help_routes.py
"""Forwarding shim for platform public documentation routes."""

from app.core.config import settings
from app.services.knowledge_hub import knowledge_hub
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
    "settings",
    "knowledge_hub",
    "DOCS",
    "available_docs",
    "list_docs",
    "read_doc",
    "endpoint_index",
    "download_bundle",
]
