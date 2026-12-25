"""FastAPI router for workspace-scoped product CRUD endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends

from app.core.deps import require_permission
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context

from . import service
from .schemas import ProductCreate, ProductResponse, ProductUpdate

router = APIRouter()


@router.get("", response_model=List[ProductResponse])
def read_products(
    skip: int = 0,
    limit: int = 100,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_products(ctx.db, ctx.workspace_id, skip=skip, limit=limit)


@router.get("/{product_id}", response_model=ProductResponse)
def read_product(
    product_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.get_product(ctx.db, ctx.workspace_id, product_id)


@router.post(
    "/",
    response_model=ProductResponse,
    dependencies=[Depends(require_permission("products:write"))],
)
def create_product(
    product: ProductCreate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.create_product(ctx.db, ctx.workspace_id, product)


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
    dependencies=[Depends(require_permission("products:write"))],
)
def update_product(
    product_id: str,
    product: ProductUpdate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.update_product(ctx.db, ctx.workspace_id, product_id, product)


@router.delete(
    "/{product_id}",
    dependencies=[Depends(require_permission("products:delete"))],
)
def delete_product(
    product_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.delete_product(ctx.db, ctx.workspace_id, product_id)
