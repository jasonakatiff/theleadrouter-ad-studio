# @moved-to backend/app/slices/catalog/profiles_router.py
"""Forwarding shim for catalog customer profile endpoints."""

from app.slices.catalog import (
    CustomerProfileBase,
    CustomerProfileCreate,
    CustomerProfileResponse as CustomerProfile,
    catalog_profiles_router as router,
)

__all__ = [
    "CustomerProfile",
    "CustomerProfileBase",
    "CustomerProfileCreate",
    "router",
]
