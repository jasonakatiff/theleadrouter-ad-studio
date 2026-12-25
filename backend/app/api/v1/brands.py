# @moved-to backend/app/slices/catalog/brands_router.py
"""Forwarding shim for catalog brand endpoints."""

from app.slices.catalog import (
    BrandColors,
    BrandCreate,
    BrandResponse as Brand,
    BrandUpdate,
    catalog_brands_router as router,
)

__all__ = ["Brand", "BrandColors", "BrandCreate", "BrandUpdate", "router"]
