"""Workspace-scoped domain service for brands, products, and customer profiles."""

from __future__ import annotations

from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from app.slices.workspace_scope import require_workspace_id, with_workspace

from .models import Brand, CustomerProfile, Product, brand_profiles, generate_uuid
from .schemas import (
    BrandCreate,
    BrandSnapshot,
    BrandUpdate,
    CustomerProfileBase,
    CustomerProfileCreate,
    ProductCreate,
    ProductSnapshot,
    ProductUpdate,
)


def _sync_brand_profiles(
    db: Session,
    workspace_id: str,
    brand_id: str,
    profile_ids: list[str],
) -> None:
    """Replace brand_profiles links using explicit workspace_id values so RLS WITH CHECK passes."""
    ws_id = require_workspace_id(workspace_id)
    db.execute(
        with_workspace(delete(brand_profiles), ws_id, brand_profiles).where(
            brand_profiles.c.brand_id == brand_id
        )
    )
    seen: set[str] = set()
    for pid in profile_ids:
        if not pid or pid in seen:
            continue
        seen.add(pid)
        profile = (
            with_workspace(db.query(CustomerProfile), ws_id, CustomerProfile)
            .filter(CustomerProfile.id == pid)
            .first()
        )
        if profile is not None:
            db.execute(
                insert(brand_profiles).values(
                    workspace_id=ws_id,
                    brand_id=brand_id,
                    profile_id=profile.id,
                )
            )


def list_brands(
    db: Session,
    workspace_id: str,
    skip: int = 0,
    limit: int = 100,
) -> List[Brand]:
    ws_id = require_workspace_id(workspace_id)
    return (
        with_workspace(db.query(Brand), ws_id, Brand)
        .offset(skip)
        .limit(limit)
        .all()
    )


def create_brand(
    db: Session,
    workspace_id: str,
    payload: BrandCreate,
) -> Brand:
    ws_id = require_workspace_id(workspace_id)
    db_brand = Brand(
        id=payload.id or generate_uuid(),
        workspace_id=ws_id,
        name=payload.name,
        logo=payload.logo,
        voice=payload.voice,
        primary_color=payload.colors.primary,
        secondary_color=payload.colors.secondary,
        highlight_color=payload.colors.highlight,
    )
    db.add(db_brand)
    db.flush()

    if payload.products:
        for p in payload.products:
            db_product = Product(
                id=p.id or generate_uuid(),
                workspace_id=ws_id,
                brand_id=db_brand.id,
                name=p.name,
                description=p.description,
                product_shots=p.product_shots,
            )
            db.add(db_product)
        db.flush()

    if payload.profileIds:
        _sync_brand_profiles(db, ws_id, db_brand.id, list(payload.profileIds))

    db.commit()
    db.expire(db_brand)
    db.refresh(db_brand)
    return db_brand


def update_brand(
    db: Session,
    workspace_id: str,
    brand_id: str,
    payload: BrandUpdate,
    current_user=None,
) -> Brand:
    ws_id = require_workspace_id(workspace_id)
    db_brand = (
        with_workspace(db.query(Brand), ws_id, Brand)
        .filter(Brand.id == brand_id)
        .first()
    )
    if db_brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")

    existing_products = {p.id: p for p in db_brand.products}
    incoming_products = payload.products or []
    incoming_product_ids: set[str] = {p.id for p in incoming_products if p.id}

    products_to_remove = [
        prod for pid, prod in existing_products.items() if pid not in incoming_product_ids
    ]
    if (
        products_to_remove
        and current_user is not None
        and not current_user.has_permission("products:delete")
    ):
        raise HTTPException(
            status_code=403,
            detail="Permission required: products:delete",
        )

    foreign_products = {}
    for p in incoming_products:
        if p.id and p.id not in existing_products:
            reassigned = (
                with_workspace(db.query(Product), ws_id, Product)
                .filter(Product.id == p.id)
                .first()
            )
            if reassigned is not None:
                if current_user is not None and not (
                    current_user.has_permission("products:write")
                    and current_user.has_permission("products:delete")
                ):
                    raise HTTPException(
                        status_code=403,
                        detail="Cannot move products belonging to another brand without product permissions",
                    )
                foreign_products[p.id] = reassigned

    db_brand.name = payload.name
    db_brand.logo = payload.logo
    db_brand.voice = payload.voice
    db_brand.primary_color = payload.colors.primary
    db_brand.secondary_color = payload.colors.secondary
    db_brand.highlight_color = payload.colors.highlight

    if payload.products:
        for p in payload.products:
            if p.id and p.id in existing_products:
                existing_product = existing_products[p.id]
                existing_product.name = p.name
                existing_product.description = p.description
                existing_product.product_shots = p.product_shots
            elif p.id:
                reassigned = foreign_products.get(p.id)
                if reassigned is not None:
                    reassigned.brand_id = brand_id
                    reassigned.name = p.name
                    reassigned.description = p.description
                    reassigned.product_shots = p.product_shots
                else:
                    db.add(
                        Product(
                            id=p.id,
                            workspace_id=ws_id,
                            brand_id=brand_id,
                            name=p.name,
                            description=p.description,
                            product_shots=p.product_shots,
                        )
                    )
            else:
                created_id = generate_uuid()
                db.add(
                    Product(
                        id=created_id,
                        workspace_id=ws_id,
                        brand_id=brand_id,
                        name=p.name,
                        description=p.description,
                        product_shots=p.product_shots,
                    )
                )
                incoming_product_ids.add(created_id)

    for prod in products_to_remove:
        db.delete(prod)

    db.flush()

    if payload.profileIds is not None:
        _sync_brand_profiles(db, ws_id, brand_id, list(payload.profileIds))

    db.commit()
    db.expire(db_brand)
    db.refresh(db_brand)
    return db_brand


def delete_brand(db: Session, workspace_id: str, brand_id: str) -> dict[str, bool]:
    ws_id = require_workspace_id(workspace_id)
    db_brand = (
        with_workspace(db.query(Brand), ws_id, Brand)
        .filter(Brand.id == brand_id)
        .first()
    )
    if db_brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    db.delete(db_brand)
    db.commit()
    return {"success": True}


def list_products(
    db: Session,
    workspace_id: str,
    skip: int = 0,
    limit: int = 100,
) -> List[Product]:
    ws_id = require_workspace_id(workspace_id)
    return (
        with_workspace(db.query(Product), ws_id, Product)
        .offset(skip)
        .limit(limit)
        .all()
    )


def get_product(db: Session, workspace_id: str, product_id: str) -> Product:
    ws_id = require_workspace_id(workspace_id)
    product = (
        with_workspace(db.query(Product), ws_id, Product)
        .filter(Product.id == product_id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def create_product(
    db: Session,
    workspace_id: str,
    payload: ProductCreate,
) -> Product:
    ws_id = require_workspace_id(workspace_id)
    owner_brand = (
        with_workspace(db.query(Brand), ws_id, Brand)
        .filter(Brand.id == payload.brand_id)
        .first()
    )
    if owner_brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")

    db_product = Product(
        id=payload.id or generate_uuid(),
        workspace_id=ws_id,
        brand_id=payload.brand_id,
        name=payload.name,
        description=payload.description,
        product_shots=payload.product_shots,
        default_url=payload.default_url,
    )
    db.add(db_product)
    db.commit()
    db.refresh(db_product)
    return db_product


def update_product(
    db: Session,
    workspace_id: str,
    product_id: str,
    payload: ProductUpdate,
) -> Product:
    ws_id = require_workspace_id(workspace_id)
    db_product = (
        with_workspace(db.query(Product), ws_id, Product)
        .filter(Product.id == product_id)
        .first()
    )
    if db_product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(db_product, key, value)

    db.commit()
    db.refresh(db_product)
    return db_product


def delete_product(
    db: Session,
    workspace_id: str,
    product_id: str,
) -> dict[str, str]:
    ws_id = require_workspace_id(workspace_id)
    db_product = (
        with_workspace(db.query(Product), ws_id, Product)
        .filter(Product.id == product_id)
        .first()
    )
    if db_product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    db.delete(db_product)
    db.commit()
    return {"message": "Product deleted successfully"}


def _serialize_profile(profile: CustomerProfile) -> dict[str, object]:
    return {
        "id": profile.id,
        "name": profile.name,
        "demographics": profile.demographics or "",
        "painPoints": profile.pain_points or "",
        "goals": profile.goals or "",
        "created_at": profile.created_at,
    }


def list_profiles(
    db: Session,
    workspace_id: str,
    skip: int = 0,
    limit: int = 100,
) -> list[dict[str, object]]:
    ws_id = require_workspace_id(workspace_id)
    profiles = (
        with_workspace(db.query(CustomerProfile), ws_id, CustomerProfile)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return [_serialize_profile(p) for p in profiles]


def create_profile(
    db: Session,
    workspace_id: str,
    payload: CustomerProfileCreate,
) -> dict[str, object]:
    ws_id = require_workspace_id(workspace_id)
    db_profile = CustomerProfile(
        id=payload.id or generate_uuid(),
        workspace_id=ws_id,
        name=payload.name,
        demographics=payload.demographics,
        pain_points=payload.painPoints,
        goals=payload.goals,
    )
    db.add(db_profile)
    db.commit()
    db.refresh(db_profile)
    return _serialize_profile(db_profile)


def update_profile(
    db: Session,
    workspace_id: str,
    profile_id: str,
    payload: CustomerProfileBase,
) -> dict[str, bool]:
    ws_id = require_workspace_id(workspace_id)
    db_profile = (
        with_workspace(db.query(CustomerProfile), ws_id, CustomerProfile)
        .filter(CustomerProfile.id == profile_id)
        .first()
    )
    if db_profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    db_profile.name = payload.name
    db_profile.demographics = payload.demographics
    db_profile.pain_points = payload.painPoints
    db_profile.goals = payload.goals

    db.commit()
    db.refresh(db_profile)
    return {"success": True}


def delete_profile(
    db: Session,
    workspace_id: str,
    profile_id: str,
) -> dict[str, bool]:
    ws_id = require_workspace_id(workspace_id)
    db_profile = (
        with_workspace(db.query(CustomerProfile), ws_id, CustomerProfile)
        .filter(CustomerProfile.id == profile_id)
        .first()
    )
    if db_profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    db.delete(db_profile)
    db.commit()
    return {"success": True}


def get_brand_snapshot(
    db: Session,
    workspace_id: str,
    brand_id: str,
) -> Optional[BrandSnapshot]:
    """Return an immutable cross-slice DTO snapshot of a workspace brand."""
    ws_id = require_workspace_id(workspace_id)
    brand = (
        with_workspace(db.query(Brand), ws_id, Brand)
        .filter(Brand.id == brand_id)
        .first()
    )
    if brand is None:
        return None
    return {
        "id": brand.id,
        "workspace_id": brand.workspace_id,
        "name": brand.name,
        "logo": brand.logo,
        "voice": brand.voice,
        "colors": {
            "primary": brand.primary_color,
            "secondary": brand.secondary_color,
            "highlight": brand.highlight_color,
        },
        "profileIds": list(brand.profileIds),
    }


def get_product_snapshot(
    db: Session,
    workspace_id: str,
    product_id: str,
) -> Optional[ProductSnapshot]:
    """Return an immutable cross-slice DTO snapshot of a workspace product."""
    ws_id = require_workspace_id(workspace_id)
    product = (
        with_workspace(db.query(Product), ws_id, Product)
        .filter(Product.id == product_id)
        .first()
    )
    if product is None:
        return None
    return {
        "id": product.id,
        "workspace_id": product.workspace_id,
        "brand_id": product.brand_id,
        "name": product.name,
        "description": product.description,
        "product_shots": list(product.product_shots or []),
        "default_url": product.default_url,
    }
