"""Public front door for the catalog vertical slice."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .models import (
    Brand,
    CustomerProfile,
    Product,
    brand_profiles,
    generate_uuid,
    new_id,
)
from .schemas import (
    BrandColors,
    BrandCreate,
    BrandResponse,
    BrandSnapshot,
    BrandUpdate,
    CustomerProfileBase,
    CustomerProfileCreate,
    CustomerProfileResponse,
    ProductCreate as ProductCreateSchema,
    ProductResponse as ProductResponseSchema,
    ProductSnapshot,
    ProductUpdate as ProductUpdateSchema,
)

if TYPE_CHECKING:
    from fastapi import APIRouter
    from .service import get_brand_snapshot, get_product_snapshot

    catalog_brands_router: APIRouter
    catalog_products_router: APIRouter
    catalog_profiles_router: APIRouter

__all__ = [
    "Brand",
    "BrandColors",
    "BrandCreate",
    "BrandResponse",
    "BrandSnapshot",
    "BrandUpdate",
    "CustomerProfile",
    "CustomerProfileBase",
    "CustomerProfileCreate",
    "CustomerProfileResponse",
    "Product",
    "ProductCreateSchema",
    "ProductResponseSchema",
    "ProductSnapshot",
    "ProductUpdateSchema",
    "brand_profiles",
    "catalog_brands_router",
    "catalog_products_router",
    "catalog_profiles_router",
    "generate_uuid",
    "get_brand_snapshot",
    "get_product_snapshot",
    "new_id",
]


def __getattr__(name: str) -> Any:
    if name == "catalog_brands_router":
        from .brands_router import router

        return router
    if name == "catalog_products_router":
        from .products_router import router

        return router
    if name == "catalog_profiles_router":
        from .profiles_router import router

        return router
    if name in {"get_brand_snapshot", "get_product_snapshot"}:
        from . import service

        return getattr(service, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
