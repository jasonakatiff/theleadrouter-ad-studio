"""FastAPI router for workspace-scoped brand CRUD endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends

from app.core.deps import require_permission
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context

from . import service
from .schemas import BrandCreate, BrandResponse, BrandUpdate

router = APIRouter()


@router.get("", response_model=List[BrandResponse])
def read_brands(
    skip: int = 0,
    limit: int = 100,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_brands(ctx.db, ctx.workspace_id, skip=skip, limit=limit)


@router.post(
    "",
    response_model=BrandResponse,
    dependencies=[Depends(require_permission("brands:write"))],
)
def create_brand(
    brand: BrandCreate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.create_brand(ctx.db, ctx.workspace_id, brand)


@router.delete(
    "/{brand_id}",
    dependencies=[Depends(require_permission("brands:delete"))],
)
def delete_brand(
    brand_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.delete_brand(ctx.db, ctx.workspace_id, brand_id)


@router.put(
    "/{brand_id}",
    response_model=BrandResponse,
    dependencies=[Depends(require_permission("brands:write"))],
)
def update_brand(
    brand_id: str,
    brand: BrandUpdate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.update_brand(
        ctx.db, ctx.workspace_id, brand_id, brand, current_user=ctx.user
    )
