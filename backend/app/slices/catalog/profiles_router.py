"""FastAPI router for workspace-scoped customer profile CRUD endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends

from app.core.deps import require_permission
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context

from . import service
from .schemas import (
    CustomerProfileBase,
    CustomerProfileCreate,
    CustomerProfileResponse,
)

router = APIRouter()


@router.get("", response_model=List[CustomerProfileResponse])
def read_profiles(
    skip: int = 0,
    limit: int = 100,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.list_profiles(ctx.db, ctx.workspace_id, skip=skip, limit=limit)


@router.post(
    "",
    response_model=CustomerProfileResponse,
    dependencies=[Depends(require_permission("brands:write"))],
)
def create_profile(
    profile: CustomerProfileCreate,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.create_profile(ctx.db, ctx.workspace_id, profile)


@router.put(
    "/{profile_id}",
    dependencies=[Depends(require_permission("brands:write"))],
)
def update_profile(
    profile_id: str,
    profile: CustomerProfileBase,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.update_profile(ctx.db, ctx.workspace_id, profile_id, profile)


@router.delete(
    "/{profile_id}",
    dependencies=[Depends(require_permission("brands:delete"))],
)
def delete_profile(
    profile_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    return service.delete_profile(ctx.db, ctx.workspace_id, profile_id)
