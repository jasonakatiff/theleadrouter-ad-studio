# @moved-to backend/app/slices/catalog/products_router.py
"""Forwarding shim for catalog product endpoints."""

from app.slices.catalog import (
    ProductCreateSchema as ProductCreate,
    ProductResponseSchema as Product,
    ProductUpdateSchema as ProductUpdate,
    catalog_products_router as router,
)

__all__ = ["Product", "ProductCreate", "ProductUpdate", "router"]
