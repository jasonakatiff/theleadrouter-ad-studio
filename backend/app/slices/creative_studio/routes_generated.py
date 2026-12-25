"""Generated ads image generation, listing, export, and batch persistence router."""

import csv
import io
import sys
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

try:
    import fal_client
except ImportError:
    fal_client = None

from app.core.config import settings
from app.core.deps import require_permission
from app.core.installation import InstallationError
from app.core.rate_limit import limiter
from app.services.generation_provider import generation_failure, record_result
from app.services.provider_settings import require_provider_key
from app.slices.catalog import Brand, Product
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception, redact_values
from .models import GeneratedAd, WinningAd
from .service import register_generated_asset


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


MAX_IMAGES_PER_GENERATION_REQUEST = 20


class ImageGenerationRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    template: Optional[Dict[str, Any]] = None
    brand: Optional[Dict[str, Any]] = None
    product: Optional[Dict[str, Any]] = None
    copy: Optional[Dict[str, Any]] = None  # noqa: A003
    count: int = Field(default=1, ge=1, le=10)
    imageSizes: List[Dict[str, Any]] = Field(min_length=1, max_length=6)
    resolution: str = "1K"
    productShots: List[str] = []
    model: str = "nano-banana-pro"
    customPrompt: Optional[str] = None
    useProductImage: bool = False

    @model_validator(mode="after")
    def validate_total_images(self):
        if self.count * len(self.imageSizes) > MAX_IMAGES_PER_GENERATION_REQUEST:
            raise ValueError(
                f"At most {MAX_IMAGES_PER_GENERATION_REQUEST} images may be generated per request"
            )
        return self


class GeneratedAdCreate(BaseModel):
    id: str
    brandId: Optional[str] = None
    productId: Optional[str] = None
    templateId: Optional[str] = None
    imageUrl: Optional[str] = None
    headline: Optional[str] = None
    body: Optional[str] = None
    cta: Optional[str] = None
    sizeName: Optional[str] = None
    dimensions: Optional[str] = None
    prompt: Optional[str] = None
    adBundleId: Optional[str] = None
    mediaType: Optional[str] = "image"
    videoUrl: Optional[str] = None
    videoId: Optional[str] = None
    thumbnailUrl: Optional[str] = None
    generationContext: Optional[Dict[str, Any]] = None


class BatchSaveRequest(BaseModel):
    ads: List[GeneratedAdCreate]


def build_comprehensive_prompt(request: ImageGenerationRequest) -> str:
    if request.customPrompt:
        return request.customPrompt

    product_name = request.product.get("name", "Product") if request.product else "Product"
    product_desc = request.product.get("description", "") if request.product else ""
    brand_name = request.brand.get("name", "") if request.brand else ""
    brand_voice = (
        request.brand.get("voice", "Professional") if request.brand else "Professional"
    )
    brand_color = (
        request.brand.get("colors", {}).get("primary", "") if request.brand else ""
    )

    mood = request.template.get("mood", "Engaging") if request.template else "Engaging"
    lighting = (
        request.template.get("lighting", "Professional lighting")
        if request.template
        else "Professional lighting"
    )
    composition = (
        request.template.get("composition", "Balanced") if request.template else "Balanced"
    )
    design_style = (
        request.template.get("design_style", "Modern") if request.template else "Modern"
    )

    parts = [
        f"Product Photography of {product_name}",
        f"- {product_desc}" if product_desc else "",
        f"{brand_name} style: {brand_voice}" if brand_name else f"Style: {brand_voice}",
        f"Primary Color: {brand_color}" if brand_color else "",
    ]
    if request.copy and request.copy.get("headline"):
        parts.append(f'Context: Visual representation of "{request.copy.get("headline")}"')
    parts.append(f"Art Direction: {mood}, {lighting}, {composition}, {design_style}")
    parts.append("High quality, photorealistic, 4k, advertising standard")
    return ". ".join([part for part in parts if part])


def get_fal_aspect_ratio(width: int, height: int) -> str:
    ratio = width / height
    ratios = [
        (1.0, "1:1"),
        (0.8, "4:5"),
        (0.5625, "9:16"),
        (0.75, "3:4"),
        (1.333, "4:3"),
        (1.778, "16:9"),
        (2.333, "21:9"),
    ]
    closest = min(ratios, key=lambda item: abs(item[0] - ratio))
    return closest[1]


async def download_and_save_image(image_url: str, prefix: str = "generated") -> str:
    from app.api.v1.uploads import upload_to_local, upload_to_r2

    http_mod = _shim("app.api.v1.generated_ads", "httpx", httpx)
    cfg = _shim("app.api.v1.generated_ads", "settings", settings)
    try:
        async with http_mod.AsyncClient(timeout=60, follow_redirects=True) as client:
            response = await client.get(image_url)
            response.raise_for_status()
        filename = f"{prefix}_{uuid.uuid4()}.png"
        if cfg.r2_enabled:
            return await upload_to_r2(response.content, filename, "image/png")
        return await upload_to_local(response.content, filename)
    except Exception:
        raise InstallationError(
            "media_save_failed",
            "Your image was generated, yet saving failed. Download the generated image below before retrying storage; do not generate it again.",
            503,
            {"recovery_url": image_url},
        ) from None


def _serialize_ad(ad: GeneratedAd) -> dict[str, Any]:
    return {
        "id": ad.id,
        "created_by_id": ad.created_by_id,
        "brand_id": ad.brand_id,
        "product_id": ad.product_id,
        "template_id": ad.template_id,
        "image_url": ad.image_url,
        "headline": ad.headline,
        "body": ad.body,
        "cta": ad.cta,
        "size_name": ad.size_name,
        "dimensions": ad.dimensions,
        "prompt": ad.prompt,
        "ad_bundle_id": ad.ad_bundle_id,
        "created_at": ad.created_at.isoformat() if ad.created_at else None,
        "media_type": ad.media_type or "image",
        "video_url": ad.video_url,
        "video_id": ad.video_id,
        "thumbnail_url": ad.thumbnail_url,
    }


generated_ads_router = APIRouter()


@generated_ads_router.post("/generate-image")
@limiter.limit("10/minute")
async def generate_image(
    payload: ImageGenerationRequest,
    request: Request = None,
    current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = getattr(ctx, "db", None)
    ws_id = require_workspace_id(getattr(ctx, "workspace_id", "default"))
    req_key_fn = _shim(
        "app.api.v1.generated_ads", "require_provider_key", require_provider_key
    )
    key = req_key_fn("fal", db)
    fal_mod = _shim("app.api.v1.generated_ads", "fal_client", fal_client)
    save_fn = _shim(
        "app.api.v1.generated_ads", "download_and_save_image", download_and_save_image
    )
    if fal_mod is None:
        raise InstallationError(
            "provider_unavailable",
            "The image generation service is not installed. Contact your installation owner.",
            503,
        )
    provider_client = fal_mod.AsyncClient(key=key)

    for size in payload.imageSizes:
        width, height = size.get("width", 1080), size.get("height", 1080)
        if (
            type(width) is not int
            or type(height) is not int
            or width <= 0
            or height <= 0
        ):
            raise InstallationError(
                "invalid_image_size", "Select a valid image size.", 422
            )

    brand_id = payload.brand.get("id") if payload.brand else None
    product_id = payload.product.get("id") if payload.product else None
    template_id = (
        payload.template.get("id")
        if payload.template and payload.template.get("type") != "style"
        else None
    )
    for model_cls, identity in (
        (Brand, brand_id),
        (Product, product_id),
        (WinningAd, template_id),
    ):
        if identity:
            found = db.scalar(
                with_workspace(
                    select(model_cls).where(model_cls.id == identity),
                    ws_id,
                    model_cls,
                )
            )
            if not found:
                raise HTTPException(
                    status_code=422,
                    detail="Select an existing brand, product and template",
                )

    bundle_id = str(uuid.uuid4())
    images = []

    for _ in range(payload.count):
        for size in payload.imageSizes:
            width, height = size.get("width", 1080), size.get("height", 1080)
            size_name = size.get("name", "Square")
            prompt = build_comprehensive_prompt(payload)
            arguments: dict[str, Any] = {
                "prompt": prompt,
                "aspect_ratio": get_fal_aspect_ratio(width, height),
            }
            model_id = (
                "fal-ai/imagen4/preview"
                if payload.model == "imagen4"
                else "fal-ai/nano-banana-pro"
            )
            if payload.useProductImage and payload.productShots:
                model_id = "fal-ai/nano-banana-pro/edit"
                arguments.update(image_urls=payload.productShots, output_format="png")
            try:
                with redact_values(key):
                    handler = await provider_client.submit(model_id, arguments=arguments)
                    result = await handler.get()
                    external_url = result["images"][0]["url"]
            except Exception as exc:
                code = getattr(getattr(exc, "response", None), "status_code", None)
                failure = generation_failure("fal", key, code)
                if images:
                    failure.details["completed_images"] = images
                raise failure from None

            record_result("fal", key, "connected")
            try:
                image_url = await save_fn(external_url)
            except InstallationError as exc:
                exc.details["completed_images"] = images
                raise

            ad = GeneratedAd(
                workspace_id=ws_id,
                id=str(uuid.uuid4()),
                created_by_id=current_user.id,
                brand_id=brand_id,
                product_id=product_id,
                template_id=template_id,
                image_url=image_url,
                media_type="image",
                size_name=size_name,
                dimensions=f"{width}x{height}",
                prompt=prompt,
                ad_bundle_id=bundle_id,
                headline=(payload.copy or {}).get("headline"),
                body=(payload.copy or {}).get("body")
                or (payload.copy or {}).get("generatedCopy"),
                cta=(payload.copy or {}).get("cta"),
                generation_context={
                    "template": payload.template,
                    "brand_colors": (payload.brand or {}).get("colors"),
                    "input_images": payload.productShots
                    if payload.useProductImage
                    else [],
                    "model": payload.model,
                },
            )
            db.add(ad)
            db.flush()
            register_generated_asset(db, ad, current_user.id, workspace_id=ws_id)
            db.commit()
            images.append(
                {
                    "id": ad.id,
                    "adBundleId": bundle_id,
                    "url": image_url,
                    "size": size_name,
                    "dimensions": f"{width}x{height}",
                    "prompt": prompt,
                }
            )

    return {"images": images}


@generated_ads_router.get("/")
def get_generated_ads(
    brand_id: Optional[str] = None,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    stmt = with_workspace(select(GeneratedAd), ctx.workspace_id, GeneratedAd)
    if brand_id:
        stmt = stmt.where(GeneratedAd.brand_id == brand_id)
    ads = ctx.db.scalars(stmt.order_by(GeneratedAd.created_at.desc())).all()
    return [_serialize_ad(ad) for ad in ads]


@generated_ads_router.get("/{ad_id}")
def get_generated_ad(
    ad_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ad = ctx.db.scalar(
        with_workspace(
            select(GeneratedAd).where(GeneratedAd.id == ad_id),
            ctx.workspace_id,
            GeneratedAd,
        )
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Ad not found")
    return _serialize_ad(ad)


@generated_ads_router.delete("/{ad_id}")
def delete_generated_ad(
    ad_id: str,
    _current_user: User = Depends(require_permission("ads:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ad = ctx.db.scalar(
        with_workspace(
            select(GeneratedAd).where(GeneratedAd.id == ad_id),
            ctx.workspace_id,
            GeneratedAd,
        )
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Ad not found")
    ctx.db.delete(ad)
    ctx.db.commit()
    return {"message": "Ad deleted successfully"}


@generated_ads_router.post("/export-csv")
def export_ads_csv(
    request: dict,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ad_ids = request.get("ids", [])
    if not ad_ids:
        raise HTTPException(status_code=400, detail="No ad IDs provided")

    ads = ctx.db.scalars(
        with_workspace(
            select(GeneratedAd).where(GeneratedAd.id.in_(ad_ids)),
            ctx.workspace_id,
            GeneratedAd,
        )
    ).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Brand ID",
            "Headline",
            "Body",
            "CTA",
            "Size",
            "Dimensions",
            "Media Type",
            "Image URL",
            "Video URL",
            "Video ID",
            "Thumbnail URL",
            "Created At",
        ]
    )
    def _csv_safe(value) -> str:
        text = "" if value is None else str(value)
        if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + text
        return text

    for ad in ads:
        writer.writerow(
            [
                _csv_safe(ad.id),
                _csv_safe(ad.brand_id or ""),
                _csv_safe(ad.headline or ""),
                _csv_safe(ad.body or ""),
                _csv_safe(ad.cta or ""),
                _csv_safe(ad.size_name or ""),
                _csv_safe(ad.dimensions or ""),
                _csv_safe(ad.media_type or "image"),
                _csv_safe(ad.image_url or ""),
                _csv_safe(ad.video_url or ""),
                _csv_safe(ad.video_id or ""),
                _csv_safe(ad.thumbnail_url or ""),
                _csv_safe(ad.created_at.isoformat() if ad.created_at else ""),
            ]
        )

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=generated-ads.csv"},
    )


@generated_ads_router.post("/batch")
def batch_save_ads(
    request: BatchSaveRequest,
    current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db = ctx.db
    ws_id = require_workspace_id(ctx.workspace_id)
    capture_fn = _shim("app.api.v1.generated_ads", "capture_exception", capture_exception)
    saved_ads = []

    for ad_data in request.ads:
        existing = db.scalar(
            with_workspace(
                select(GeneratedAd).where(GeneratedAd.id == ad_data.id),
                ws_id,
                GeneratedAd,
            )
        )
        if existing:
            continue

        template_id = ad_data.templateId
        if template_id:
            template_exists = db.scalar(
                with_workspace(
                    select(WinningAd.id).where(WinningAd.id == template_id),
                    ws_id,
                    WinningAd,
                )
            )
            if not template_exists:
                template_id = None

        new_ad = GeneratedAd(
            workspace_id=ws_id,
            id=ad_data.id,
            created_by_id=current_user.id,
            generation_context=ad_data.generationContext,
            brand_id=ad_data.brandId,
            product_id=ad_data.productId,
            template_id=template_id,
            image_url=ad_data.imageUrl,
            headline=ad_data.headline,
            body=ad_data.body,
            cta=ad_data.cta,
            size_name=ad_data.sizeName,
            dimensions=ad_data.dimensions,
            prompt=ad_data.prompt,
            ad_bundle_id=ad_data.adBundleId,
            media_type=ad_data.mediaType or "image",
            video_url=ad_data.videoUrl,
            video_id=ad_data.videoId,
            thumbnail_url=ad_data.thumbnailUrl,
        )
        db.add(new_ad)
        db.flush()
        register_generated_asset(db, new_ad, current_user.id, workspace_id=ws_id)
        saved_ads.append(new_ad)

    try:
        db.commit()
        return {"message": f"Saved {len(saved_ads)} ads", "count": len(saved_ads)}
    except Exception as exc:
        capture_fn(exc, "generated_ads.batch_save_ads")
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))
