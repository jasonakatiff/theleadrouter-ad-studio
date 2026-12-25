"""Creative library upload, analysis, revision history, and archival router."""

import json
from pathlib import Path
import shutil
import sys
from typing import Annotated, Any, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select

from app.core.deps import require_permission
from app.core.rate_limit import limiter
from app.creatives.analysis import MODEL, analyze_media, failure_message
from app.creatives.grouping import suggest_creative_groups
from app.creatives.schemas import (
    CUSTOM_TAG_KEY_RE,
    CreativeGroupRequest,
    CreativeMetadata,
    MetadataEdit,
    validate_custom_tags,
)
from app.slices.delivery import DeliveryRoute, page, problem
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception
from .models import CreativeAsset, CreativeEvent, GeneratedAd
from .service import (
    creative_now,
    lock_asset,
    record_creative_event,
    register_generated_asset,
)

MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
}


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


def store_upload(file):
    from app.api.v1.uploads import UPLOAD_DIR, get_s3_client
    from app.core.config import settings

    extension = Path(file.filename or "").suffix.lower()
    mime = MEDIA_TYPES.get(extension)
    if not mime or file.content_type != mime:
        problem(
            422,
            "MEDIA_TYPE",
            "Select a supported image or video with a matching file type",
        )
    maximum = (500 if mime.startswith("video/") else 10) * 1024 * 1024
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if not size or size > maximum:
        problem(422, "MEDIA_SIZE", "Images must be 1 byte–10 MB; videos 1 byte–500 MB")
    signature = file.file.read(16)
    file.file.seek(0)
    valid = {
        ".png": signature.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": signature.startswith(b"\xff\xd8\xff"),
        ".jpeg": signature.startswith(b"\xff\xd8\xff"),
        ".gif": signature.startswith((b"GIF87a", b"GIF89a")),
        ".webp": signature[:4] == b"RIFF" and signature[8:12] == b"WEBP",
        ".mp4": signature[4:8] == b"ftyp",
        ".mov": signature[4:8] in {b"ftyp", b"moov", b"mdat", b"wide"},
        ".webm": signature.startswith(b"\x1aE\xdf\xa3"),
        ".avi": signature[:4] == b"RIFF" and signature[8:12] == b"AVI ",
    }[extension]
    if not valid:
        problem(422, "MEDIA_CONTENT", "File contents do not match the selected format")
    storage = get_s3_client()
    if not storage:
        filename = "creative-" + str(uuid4()) + extension
        destination = UPLOAD_DIR / filename
        try:
            with destination.open("xb") as target:
                shutil.copyfileobj(file.file, target, length=1024 * 1024)
        except OSError:
            destination.unlink(missing_ok=True)
            problem(502, "UPLOAD_FAILED", "Creative storage upload failed; retry the upload")
        return settings.PUBLIC_API_URL.rstrip("/") + "/uploads/" + filename
    if not settings.R2_PUBLIC_URL.startswith("https://"):
        problem(
            503,
            "STORAGE_REQUIRED",
            "Creative uploads require Cloudflare R2 shared storage",
        )
    key = "creatives/" + str(uuid4()) + extension
    try:
        storage.upload_fileobj(
            file.file, settings.R2_BUCKET_NAME, key, ExtraArgs={"ContentType": mime}
        )
    except Exception:
        problem(
            502, "UPLOAD_FAILED", "Creative storage upload failed; retry the upload"
        )
    return settings.R2_PUBLIC_URL.rstrip("/") + "/" + key


def asset_json(db, asset: CreativeAsset, user: Any) -> dict[str, Any]:
    creator = db.get(User, asset.created_by_id) if asset.created_by_id else None
    return {
        "id": asset.id,
        "name": asset.name,
        "source_type": asset.source_type,
        "generated_ad_id": asset.generated_ad_id,
        "media_url": asset.media_url,
        "media_type": asset.media_type,
        "thumbnail_url": asset.thumbnail_url,
        "created_by_id": asset.created_by_id,
        "created_by_name": creator.name if creator else None,
        "registered_by_id": asset.registered_by_id,
        "created_at": asset.created_at,
        "metadata": asset.metadata_values,
        "custom_tags": asset.custom_tags or {},
        "metadata_revision": asset.metadata_revision,
        "generation_context": asset.generation_context,
        "analysis_status": asset.analysis_status,
        "analysis_error": asset.analysis_error,
        "analysis_model": asset.analysis_model,
        "analyzed_at": asset.analyzed_at,
        "analyzed_by_id": asset.analyzed_by_id,
        "can_edit": user.has_role("admin") or asset.created_by_id == user.id,
        "archived_at": asset.archived_at,
    }


def get_asset(
    db,
    identity: str,
    user: Any,
    edit: bool = False,
    workspace_id: str = "default",
) -> CreativeAsset:
    lock_asset(db, identity)
    asset = db.scalar(
        with_workspace(
            select(CreativeAsset).where(CreativeAsset.id == identity),
            workspace_id,
            CreativeAsset,
        ).execution_options(populate_existing=True)
    )
    if not asset or asset.archived_at:
        problem(404, "NOT_FOUND", "Creative not found")
    if edit and not (user.has_role("admin") or asset.created_by_id == user.id):
        problem(
            403,
            "CREATIVE_OWNER_REQUIRED",
            "Only the creator or an admin can edit this creative",
        )
    return asset


creatives_router = APIRouter(route_class=DeliveryRoute)


@creatives_router.get("")
def list_assets(
    search: str = Query("", max_length=200),
    source_type: Optional[Literal["system_generated", "external_upload"]] = None,
    created_by_id: Optional[str] = None,
    tag_key: Optional[str] = Query(None, max_length=64),
    tag_value: Optional[str] = Query(None, max_length=200),
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    if (tag_key is None) != (tag_value is None):
        problem(
            422,
            "VALIDATION_ERROR",
            "Both tag_key and tag_value must be provided together",
        )
    statement = with_workspace(
        select(CreativeAsset).where(CreativeAsset.archived_at.is_(None)),
        ctx.workspace_id,
        CreativeAsset,
    )
    if search:
        statement = statement.where(CreativeAsset.name.ilike("%" + search + "%"))
    if source_type:
        statement = statement.where(CreativeAsset.source_type == source_type)
    if created_by_id:
        statement = statement.where(CreativeAsset.created_by_id == created_by_id)
    if tag_key is not None and tag_value is not None:
        if not CUSTOM_TAG_KEY_RE.fullmatch(tag_key):
            problem(
                422,
                "VALIDATION_ERROR",
                "Invalid tag_key: must match ^[a-z][a-z0-9_]{0,63}$",
            )
        cleaned_tag_value = tag_value.strip()
        if not cleaned_tag_value:
            problem(422, "VALIDATION_ERROR", "tag_value cannot be blank")
        statement = statement.where(
            CreativeAsset.custom_tags.op("->>")(tag_key) == cleaned_tag_value
        )
    total = ctx.db.scalar(select(func.count()).select_from(statement.subquery()))
    assets = ctx.db.scalars(
        statement.order_by(CreativeAsset.created_at.desc(), CreativeAsset.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return page([asset_json(ctx.db, asset, ctx.user) for asset in assets], total, limit, offset)


@creatives_router.post("/uploads", status_code=201)
def upload_asset(
    file: UploadFile = File(Ellipsis),
    name: Optional[str] = Form(default=None),
    custom_tags_json: Optional[str] = Form(default=None),
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    parsed_tags = {}
    if custom_tags_json is not None and custom_tags_json.strip():
        try:
            raw_tags = json.loads(custom_tags_json)
        except ValueError:
            problem(422, "VALIDATION_ERROR", "custom_tags_json must be valid JSON")
        try:
            parsed_tags = validate_custom_tags(raw_tags)
        except ValueError as exc:
            problem(422, "VALIDATION_ERROR", str(exc))

    asset_name = Path(file.filename or "Uploaded creative").name[:255]
    if name is not None:
        cleaned_name = " ".join(name.split())
        if not cleaned_name or len(cleaned_name) > 255:
            problem(422, "VALIDATION_ERROR", "name must be 1..255 characters")
        asset_name = cleaned_name

    upload_fn = _shim("app.creatives.api", "store_upload", store_upload)
    ws_id = require_workspace_id(ctx.workspace_id)
    url = upload_fn(file)
    content_type = file.content_type or ""
    asset = CreativeAsset(
        workspace_id=ws_id,
        name=asset_name,
        source_type="external_upload",
        media_url=url,
        media_type="video" if content_type.startswith("video/") else "image",
        created_by_id=user.id,
        registered_by_id=user.id,
        metadata_values=CreativeMetadata().model_dump(),
        custom_tags=parsed_tags,
    )
    ctx.db.add(asset)
    ctx.db.flush()
    record_creative_event(
        ctx.db,
        asset,
        user.id,
        "uploaded",
        {"custom_tags": parsed_tags} if parsed_tags else None,
        workspace_id=ws_id,
    )
    ctx.db.commit()
    return asset_json(ctx.db, asset, user)


@creatives_router.post("/generated/{generated_id}")
def register(
    generated_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    ad = ctx.db.scalar(
        with_workspace(
            select(GeneratedAd).where(GeneratedAd.id == generated_id),
            ws_id,
            GeneratedAd,
        )
    )
    if not ad:
        problem(404, "NOT_FOUND", "Generated creative not found")
    try:
        asset = register_generated_asset(ctx.db, ad, user.id, workspace_id=ws_id)
    except ValueError as error:
        problem(422, "MEDIA_REQUIRED", str(error))
    if asset.archived_at:
        problem(409, "ARCHIVED", "This creative was archived")
    ctx.db.commit()
    return asset_json(ctx.db, asset, user)


@creatives_router.post("/group-suggestions")
@limiter.limit("10/minute")
def group_suggestions(
    request: Request,
    payload: CreativeGroupRequest,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    rows = ctx.db.scalars(
        with_workspace(
            select(CreativeAsset).where(
                CreativeAsset.id.in_(payload.creative_ids),
                CreativeAsset.archived_at.is_(None),
            ),
            ctx.workspace_id,
            CreativeAsset,
        )
    ).all()
    by_id = {asset.id: asset for asset in rows}
    missing = [cid for cid in payload.creative_ids if cid not in by_id]
    if missing:
        problem(
            404,
            "NOT_FOUND",
            "One or more selected creatives could not be found",
        )
    ordered_assets = [by_id[cid] for cid in payload.creative_ids]
    suggest_fn = _shim(
        "app.creatives.api", "suggest_creative_groups", suggest_creative_groups
    )
    capture_fn = _shim("app.creatives.api", "capture_exception", capture_exception)
    try:
        groups = suggest_fn(
            ordered_assets,
            group_count=payload.group_count,
            max_per_group=payload.max_per_group,
            base_name=payload.base_name,
        )
    except Exception as error:
        capture_fn(error, "creatives.group_suggestions")
        problem(502, "GROUPING_FAILED", failure_message(error))
    return {"groups": groups, "model": MODEL}


@creatives_router.get("/{asset_id}")
def detail(
    asset_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    asset = get_asset(ctx.db, asset_id, ctx.user, workspace_id=ctx.workspace_id)
    return asset_json(ctx.db, asset, ctx.user)


@creatives_router.post("/{asset_id}/analyze")
def analyze(
    asset_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    # Read target metadata without holding a transaction advisory lock across external I/O
    asset = ctx.db.scalar(
        with_workspace(
            select(CreativeAsset).where(CreativeAsset.id == asset_id),
            ws_id,
            CreativeAsset,
        )
    )
    if not asset or asset.archived_at:
        problem(404, "NOT_FOUND", "Creative not found")
    if asset.analysis_status == "ready":
        return asset_json(ctx.db, asset, user)
    media_url = asset.media_url
    media_type = asset.media_type
    ctx.db.commit()

    analyze_fn = _shim("app.creatives.api", "analyze_media", analyze_media)
    capture_fn = _shim("app.creatives.api", "capture_exception", capture_exception)
    lock_fn = _shim("app.creatives.api", "lock_asset", lock_asset)
    try:
        values = analyze_fn(media_url, media_type)
        values["talent_gender"] = None
        validated_metadata = CreativeMetadata.model_validate(values).model_dump()
    except Exception as error:
        capture_fn(error, "creatives.analyze")
        error_msg = failure_message(error)
        lock_fn(ctx.db, asset_id)
        asset = ctx.db.scalar(
            with_workspace(
                select(CreativeAsset).where(CreativeAsset.id == asset_id),
                ws_id,
                CreativeAsset,
            )
        )
        if not asset or asset.archived_at:
            problem(404, "NOT_FOUND", "Creative not found")
        if asset.analysis_status == "ready":
            return asset_json(ctx.db, asset, user)
        asset.analysis_status = "failed"
        asset.analysis_error = error_msg
        record_creative_event(ctx.db, asset, user.id, "analysis_failed", workspace_id=ws_id)
        ctx.db.commit()
        problem(502, "ANALYSIS_FAILED", asset.analysis_error)

    # Re-acquire brief advisory lock only to persist the completed result
    lock_fn(ctx.db, asset_id)
    asset = ctx.db.scalar(
        with_workspace(
            select(CreativeAsset).where(CreativeAsset.id == asset_id),
            ws_id,
            CreativeAsset,
        )
    )
    if not asset or asset.archived_at:
        problem(404, "NOT_FOUND", "Creative not found")
    if asset.analysis_status == "ready":
        return asset_json(ctx.db, asset, user)
    asset.metadata_values = validated_metadata
    asset.metadata_revision += 1
    asset.analysis_status = "ready"
    asset.analysis_error = None
    asset.analyzed_by_id = user.id
    asset.analyzed_at = creative_now()
    asset.analysis_model = MODEL
    record_creative_event(
        ctx.db,
        asset,
        user.id,
        "analyzed",
        {
            "revision": asset.metadata_revision,
            "metadata": asset.metadata_values,
            "model": MODEL,
        },
        workspace_id=ws_id,
    )
    ctx.db.commit()
    return asset_json(ctx.db, asset, user)


@creatives_router.get("/{asset_id}/events")
def history(
    asset_id: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    found = ctx.db.scalar(
        with_workspace(
            select(CreativeAsset).where(CreativeAsset.id == asset_id),
            ctx.workspace_id,
            CreativeAsset,
        )
    )
    if not found:
        problem(404, "NOT_FOUND", "Creative not found")
    statement = with_workspace(
        select(CreativeEvent).where(CreativeEvent.asset_id == asset_id),
        ctx.workspace_id,
        CreativeEvent,
    )
    total = ctx.db.scalar(select(func.count()).select_from(statement.subquery()))
    rows = ctx.db.scalars(
        statement.order_by(CreativeEvent.created_at.desc(), CreativeEvent.id)
        .offset(offset)
        .limit(limit)
    ).all()
    actor_ids = [row.actor_id for row in rows if row.actor_id]
    users = (
        {
            member.id: member.name
            for member in ctx.db.scalars(select(User).where(User.id.in_(actor_ids)))
        }
        if actor_ids
        else {}
    )
    return page(
        [
            {
                "id": row.id,
                "actor_id": row.actor_id,
                "actor_name": users.get(row.actor_id),
                "action": row.action,
                "created_at": row.created_at,
                "details": row.details,
            }
            for row in rows
        ],
        total,
        limit,
        offset,
    )


@creatives_router.patch("/{asset_id}")
def edit(
    asset_id: str,
    data: MetadataEdit,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    asset = get_asset(ctx.db, asset_id, user, edit=True, workspace_id=ws_id)
    if (
        asset.analysis_status != "ready"
        or asset.metadata_revision != data.expected_revision
    ):
        problem(
            409,
            "REVISION_CONFLICT",
            "Creative changed or analysis is incomplete; reload before editing",
        )
    previous = asset.metadata_values
    previous_tags = asset.custom_tags or {}
    previous_name = asset.name
    if data.metadata is not None:
        asset.metadata_values = data.metadata.model_dump()
    if data.custom_tags is not None:
        asset.custom_tags = data.custom_tags
    if data.name is not None:
        asset.name = data.name
    asset.metadata_revision += 1
    details = {
        "revision": asset.metadata_revision,
        "before": previous,
        "metadata": asset.metadata_values,
    }
    if data.custom_tags is not None:
        details["before_custom_tags"] = previous_tags
        details["custom_tags"] = asset.custom_tags
    if data.name is not None:
        details["before_name"] = previous_name
        details["name"] = asset.name
    record_creative_event(
        ctx.db,
        asset,
        user.id,
        "metadata_edited",
        details,
        workspace_id=ws_id,
    )
    ctx.db.commit()
    return asset_json(ctx.db, asset, user)


@creatives_router.delete("/{asset_id}")
def archive(
    asset_id: str,
    user: User = Depends(require_permission("campaigns:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    asset = get_asset(ctx.db, asset_id, user, edit=True, workspace_id=ws_id)
    asset.archived_at = creative_now()
    record_creative_event(ctx.db, asset, user.id, "archived", workspace_id=ws_id)
    ctx.db.commit()
    return {"id": asset.id, "archived_at": asset.archived_at}
