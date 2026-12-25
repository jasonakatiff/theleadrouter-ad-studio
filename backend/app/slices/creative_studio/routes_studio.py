"""Templates, prompts, ad styles, ad remix, and copy generation routers for creative_studio."""

import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Annotated, Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from app.api.v1.uploads import ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE
from app.core.deps import require_permission
from app.core.installation import InstallationError
from app.core.rate_limit import limiter
from app.database import get_db
from app.schemas.ad_blueprint import (
    AdBlueprint,
    AdConcept,
    BrandData,
    DeconstructRequest,
    ReconstructRequest,
)
from app.schemas.template import WinningAd as WinningAdSchema
from app.services.ad_remix_service import deconstruct_template, reconstruct_ad
from app.services.generation_provider import generate_gemini_text
from app.services.provider_settings import require_provider_key
from app.slices.catalog import Brand, CustomerProfile, Product
from app.slices.platform import User
from app.slices.workspace_deps import WorkspaceContext, get_workspace_context
from app.slices.workspace_scope import require_workspace_id, with_workspace
from app.telemetry.runtime import capture_exception
from .models import AdStyle, Prompt, WinningAd

UPLOAD_DIR = Path(__file__).resolve().parents[3] / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _shim(mod_name: str, attr: str, default: Any) -> Any:
    mod = sys.modules.get(mod_name)
    return getattr(mod, attr, default) if mod is not None else default


# --- Templates Router ---
templates_router = APIRouter()


@templates_router.get("/", response_model=List[WinningAdSchema])
def read_winning_ads(
    search: Optional[str] = None,
    category: Optional[str] = None,
    style: Optional[str] = None,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    stmt = with_workspace(select(WinningAd), ctx.workspace_id, WinningAd)
    if category:
        stmt = stmt.where(WinningAd.template_category == category)
    if style:
        stmt = stmt.where(WinningAd.design_style == style)
    if search:
        term = f"%{search}%"
        stmt = stmt.where(
            or_(
                WinningAd.name.ilike(term),
                WinningAd.tags.ilike(term),
                WinningAd.product_name.ilike(term),
            )
        )
    return list(ctx.db.scalars(stmt).all())


@templates_router.get("/filters")
def read_template_filters(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    cat_stmt = with_workspace(
        select(WinningAd.template_category)
        .distinct()
        .where(WinningAd.template_category.is_not(None)),
        ctx.workspace_id,
        WinningAd,
    )
    style_stmt = with_workspace(
        select(WinningAd.design_style)
        .distinct()
        .where(WinningAd.design_style.is_not(None)),
        ctx.workspace_id,
        WinningAd,
    )
    return {
        "categories": list(ctx.db.scalars(cat_stmt).all()),
        "styles": list(ctx.db.scalars(style_stmt).all()),
    }


@templates_router.get("/{id}/preview", response_model=WinningAdSchema)
def read_template_preview(
    id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    template = ctx.db.scalar(
        with_workspace(
            select(WinningAd).where(WinningAd.id == id),
            ctx.workspace_id,
            WinningAd,
        )
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return template


def _is_valid_image_signature(ext: str, header: bytes) -> bool:
    return {
        ".png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": header.startswith(b"\xff\xd8\xff"),
        ".jpeg": header.startswith(b"\xff\xd8\xff"),
        ".gif": header.startswith((b"GIF87a", b"GIF89a")),
        ".webp": len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP",
    }.get(ext, False)


MAX_TEMPLATE_UPLOAD_FILES = 20


def _write_template_bytes(file_path: Path, content: bytes) -> None:
    with file_path.open("xb") as buffer:
        buffer.write(content)


@templates_router.post("/upload")
@limiter.limit("20/minute")
async def upload_winning_ad(
    request: Request,
    images: List[UploadFile] = File(Ellipsis),
    _current_user: User = Depends(require_permission("templates:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    if not images:
        raise HTTPException(status_code=400, detail="At least one image file is required.")
    if len(images) > MAX_TEMPLATE_UPLOAD_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_TEMPLATE_UPLOAD_FILES} template images may be uploaded per request.",
        )

    validated = []
    for image in images:
        raw_name = image.filename or ""
        if not raw_name or "\x00" in raw_name:
            raise HTTPException(status_code=400, detail="Invalid filename.")

        safe_name = os.path.basename(raw_name.replace("\\", "/")).strip()
        if safe_name in {"", ".", ".."}:
            raise HTTPException(status_code=400, detail="Invalid filename.")

        ext = Path(safe_name).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid image type. Allowed types: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}",
            )

        content = await image.read(MAX_IMAGE_SIZE + 1)
        if not content or len(content) > MAX_IMAGE_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"Image must be between 1 byte and {MAX_IMAGE_SIZE // (1024 * 1024)} MB.",
            )

        if not _is_valid_image_signature(ext, content[:16]):
            raise HTTPException(
                status_code=400,
                detail="File contents do not match the declared image format.",
            )

        validated.append((safe_name[:255], ext, content))

    upload_dir = _shim("app.api.v1.templates", "UPLOAD_DIR", UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    ws_id = require_workspace_id(ctx.workspace_id)
    written_paths: List[Path] = []
    saved_ads: List[WinningAd] = []
    try:
        for safe_name, ext, content in validated:
            filename = f"template_{uuid.uuid4()}{ext}"
            file_path = upload_dir / filename
            await asyncio.to_thread(_write_template_bytes, file_path, content)
            written_paths.append(file_path)

            new_ad = WinningAd(
                workspace_id=ws_id,
                name=safe_name,
                image_url=f"/uploads/{filename}",
                filename=filename,
                template_category="Uploaded",
                design_style="Unknown",
            )
            ctx.db.add(new_ad)
            saved_ads.append(new_ad)

        ctx.db.commit()
        for ad in saved_ads:
            ctx.db.refresh(ad)
    except Exception:
        ctx.db.rollback()
        for file_path in written_paths:
            file_path.unlink(missing_ok=True)
        raise

    return {
        "message": f"Successfully uploaded {len(saved_ads)} templates",
        "ads": saved_ads,
    }


# --- Prompts Router ---
prompts_router = APIRouter()


class PromptCreate(BaseModel):
    id: str
    name: str
    category: str
    description: Optional[str] = None
    variables: Optional[List[str]] = None
    template: str
    notes: Optional[str] = None


class PromptUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    variables: Optional[List[str]] = None
    template: Optional[str] = None
    notes: Optional[str] = None


class PromptResponse(BaseModel):
    id: str
    name: str
    category: str
    description: Optional[str] = None
    variables: Optional[List[str]] = None
    template: str
    notes: Optional[str] = None

    class Config:
        from_attributes = True


@prompts_router.get("/", response_model=List[PromptResponse])
def get_prompts(ctx: WorkspaceContext = Depends(get_workspace_context)):
    return list(ctx.db.scalars(with_workspace(select(Prompt), ctx.workspace_id, Prompt)).all())


@prompts_router.get("/{prompt_id}", response_model=PromptResponse)
def get_prompt(
    prompt_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    prompt = ctx.db.scalar(
        with_workspace(
            select(Prompt).where(Prompt.id == prompt_id),
            ctx.workspace_id,
            Prompt,
        )
    )
    if not prompt:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return prompt


@prompts_router.post("/", response_model=PromptResponse)
def create_prompt(
    prompt: PromptCreate,
    _current_user: User = Depends(require_permission("templates:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    existing = ctx.db.scalar(
        with_workspace(
            select(Prompt).where(Prompt.id == prompt.id),
            ws_id,
            Prompt,
        )
    )
    if existing:
        raise HTTPException(status_code=400, detail="Prompt with this ID already exists")

    db_prompt = Prompt(workspace_id=ws_id, **prompt.model_dump())
    ctx.db.add(db_prompt)
    ctx.db.commit()
    ctx.db.refresh(db_prompt)
    return db_prompt


@prompts_router.put("/{prompt_id}", response_model=PromptResponse)
def update_prompt(
    prompt_id: str,
    prompt: PromptUpdate,
    _current_user: User = Depends(require_permission("templates:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db_prompt = ctx.db.scalar(
        with_workspace(
            select(Prompt).where(Prompt.id == prompt_id),
            ctx.workspace_id,
            Prompt,
        )
    )
    if not db_prompt:
        raise HTTPException(status_code=404, detail="Prompt not found")

    for field, value in prompt.model_dump(exclude_unset=True).items():
        setattr(db_prompt, field, value)

    ctx.db.commit()
    ctx.db.refresh(db_prompt)
    return db_prompt


@prompts_router.delete("/{prompt_id}")
def delete_prompt(
    prompt_id: str,
    _current_user: User = Depends(require_permission("templates:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db_prompt = ctx.db.scalar(
        with_workspace(
            select(Prompt).where(Prompt.id == prompt_id),
            ctx.workspace_id,
            Prompt,
        )
    )
    if not db_prompt:
        raise HTTPException(status_code=404, detail="Prompt not found")

    ctx.db.delete(db_prompt)
    ctx.db.commit()
    return {"message": "Prompt deleted successfully"}


# --- Ad Styles Router ---
ad_styles_router = APIRouter()


class AdStyleCreate(BaseModel):
    id: str
    name: str
    category: str
    description: Optional[str] = None
    best_for: Optional[List[str]] = None
    visual_layout: Optional[str] = None
    psychology: Optional[str] = None
    mood: Optional[str] = None
    lighting: Optional[str] = None
    composition: Optional[str] = None
    design_style: Optional[str] = None
    prompt: Optional[str] = None


class AdStyleUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    best_for: Optional[List[str]] = None
    visual_layout: Optional[str] = None
    psychology: Optional[str] = None
    mood: Optional[str] = None
    lighting: Optional[str] = None
    composition: Optional[str] = None
    design_style: Optional[str] = None
    prompt: Optional[str] = None


class AdStyleResponse(BaseModel):
    id: str
    name: str
    category: str
    description: Optional[str] = None
    best_for: Optional[List[str]] = None
    bestFor: Optional[List[str]] = None
    visual_layout: Optional[str] = None
    visualLayout: Optional[str] = None
    psychology: Optional[str] = None
    mood: Optional[str] = None
    lighting: Optional[str] = None
    composition: Optional[str] = None
    design_style: Optional[str] = None
    prompt: Optional[str] = None

    class Config:
        from_attributes = True

    @classmethod
    def from_orm(cls, obj):
        return cls(
            id=obj.id,
            name=obj.name,
            category=obj.category,
            description=obj.description,
            best_for=obj.best_for,
            bestFor=obj.best_for,
            visual_layout=obj.visual_layout,
            visualLayout=obj.visual_layout,
            psychology=obj.psychology,
            mood=obj.mood,
            lighting=obj.lighting,
            composition=obj.composition,
            design_style=obj.design_style,
            prompt=obj.prompt,
        )


@ad_styles_router.get("/", response_model=List[AdStyleResponse])
def get_ad_styles(
    category: Optional[str] = None,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    stmt = with_workspace(select(AdStyle), ctx.workspace_id, AdStyle)
    if category:
        stmt = stmt.where(AdStyle.category == category)
    return list(ctx.db.scalars(stmt).all())


@ad_styles_router.get("/{style_id}", response_model=AdStyleResponse)
def get_ad_style(
    style_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    style = ctx.db.scalar(
        with_workspace(
            select(AdStyle).where(AdStyle.id == style_id),
            ctx.workspace_id,
            AdStyle,
        )
    )
    if not style:
        raise HTTPException(status_code=404, detail="Ad style not found")
    return style


@ad_styles_router.post("/", response_model=AdStyleResponse)
def create_ad_style(
    style: AdStyleCreate,
    _current_user: User = Depends(require_permission("templates:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = require_workspace_id(ctx.workspace_id)
    existing = ctx.db.scalar(
        with_workspace(
            select(AdStyle).where(AdStyle.id == style.id),
            ws_id,
            AdStyle,
        )
    )
    if existing:
        raise HTTPException(status_code=400, detail="Ad style with this ID already exists")

    db_style = AdStyle(workspace_id=ws_id, **style.model_dump())
    ctx.db.add(db_style)
    ctx.db.commit()
    ctx.db.refresh(db_style)
    return db_style


@ad_styles_router.put("/{style_id}", response_model=AdStyleResponse)
def update_ad_style(
    style_id: str,
    style: AdStyleUpdate,
    _current_user: User = Depends(require_permission("templates:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db_style = ctx.db.scalar(
        with_workspace(
            select(AdStyle).where(AdStyle.id == style_id),
            ctx.workspace_id,
            AdStyle,
        )
    )
    if not db_style:
        raise HTTPException(status_code=404, detail="Ad style not found")

    for field, value in style.model_dump(exclude_unset=True).items():
        setattr(db_style, field, value)

    ctx.db.commit()
    ctx.db.refresh(db_style)
    return db_style


@ad_styles_router.delete("/{style_id}")
def delete_ad_style(
    style_id: str,
    _current_user: User = Depends(require_permission("templates:delete")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    db_style = ctx.db.scalar(
        with_workspace(
            select(AdStyle).where(AdStyle.id == style_id),
            ctx.workspace_id,
            AdStyle,
        )
    )
    if not db_style:
        raise HTTPException(status_code=404, detail="Ad style not found")

    ctx.db.delete(db_style)
    ctx.db.commit()
    return {"message": "Ad style deleted successfully"}


# --- Ad Remix Router ---
ad_remix_router = APIRouter()


@ad_remix_router.post("/deconstruct", response_model=AdBlueprint)
async def deconstruct_ad_template(
    request: DeconstructRequest,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    template = ctx.db.scalar(
        with_workspace(
            select(WinningAd).where(WinningAd.id == str(request.template_id)),
            ctx.workspace_id,
            WinningAd,
        )
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    deconstruct_fn = _shim("app.api.v1.ad_remix", "deconstruct_template", deconstruct_template)
    capture_fn = _shim("app.api.v1.ad_remix", "capture_exception", capture_exception)
    try:
        blueprint = await deconstruct_fn(template.image_url, ctx.db)
        template.blueprint_json = blueprint.model_dump()
        template.blueprint_analyzed_at = func.now()
        ctx.db.commit()
        return blueprint
    except InstallationError:
        raise
    except Exception as exc:
        capture_fn(exc, "ad_remix.deconstruct_ad_template", message="Template analysis failed.")
        raise HTTPException(
            status_code=502,
            detail="Template analysis failed. Check the image and try again.",
        ) from None


@ad_remix_router.post("/reconstruct", response_model=AdConcept)
async def reconstruct_ad_from_blueprint(
    request: ReconstructRequest,
    _current_user: User = Depends(require_permission("ads:write")),
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    ws_id = ctx.workspace_id
    template = ctx.db.scalar(
        with_workspace(
            select(WinningAd).where(WinningAd.id == str(request.template_id)),
            ws_id,
            WinningAd,
        )
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if not template.blueprint_json:
        raise HTTPException(
            status_code=400,
            detail="Template has not been deconstructed yet. Run /deconstruct first.",
        )

    brand = ctx.db.scalar(
        with_workspace(select(Brand).where(Brand.id == str(request.brand_id)), ws_id, Brand)
    )
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    product = ctx.db.scalar(
        with_workspace(
            select(Product).where(Product.id == str(request.product_id)), ws_id, Product
        )
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    profile = ctx.db.scalar(
        with_workspace(
            select(CustomerProfile).where(CustomerProfile.id == str(request.profile_id)),
            ws_id,
            CustomerProfile,
        )
    )
    if not profile:
        raise HTTPException(status_code=404, detail="Customer profile not found")

    brand_data = BrandData(
        brand_name=brand.name,
        brand_voice=brand.voice,
        product_name=product.name,
        product_description=product.description or "",
        audience_demographics=profile.demographics or "",
        audience_pain_points=profile.pain_points or "",
        audience_goals=profile.goals or "",
        campaign_offer=request.campaign_offer,
        campaign_urgency=request.campaign_urgency,
        campaign_messaging=request.campaign_messaging,
    )
    blueprint = AdBlueprint(**template.blueprint_json)

    reconstruct_fn = _shim("app.api.v1.ad_remix", "reconstruct_ad", reconstruct_ad)
    capture_fn = _shim("app.api.v1.ad_remix", "capture_exception", capture_exception)
    try:
        return await reconstruct_fn(blueprint, brand_data, ctx.db)
    except InstallationError:
        raise
    except Exception as exc:
        capture_fn(
            exc, "ad_remix.reconstruct_ad_from_blueprint", message="Ad reconstruction failed."
        )
        raise HTTPException(
            status_code=502,
            detail="The provider returned unusable ad content. Check your brief and try again.",
        ) from None


@ad_remix_router.get("/blueprints/{template_id}", response_model=AdBlueprint)
async def get_template_blueprint(
    template_id: str,
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    template = ctx.db.scalar(
        with_workspace(
            select(WinningAd).where(WinningAd.id == template_id),
            ctx.workspace_id,
            WinningAd,
        )
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if not template.blueprint_json:
        raise HTTPException(
            status_code=404, detail="Template has not been deconstructed yet"
        )
    return AdBlueprint(**template.blueprint_json)


@ad_remix_router.get("/blueprints", response_model=List[dict])
async def list_templates_with_blueprints(
    ctx: WorkspaceContext = Depends(get_workspace_context),
):
    templates = ctx.db.scalars(
        with_workspace(
            select(WinningAd).where(WinningAd.blueprint_json.is_not(None)),
            ctx.workspace_id,
            WinningAd,
        )
    ).all()
    return [
        {
            "template_id": t.id,
            "template_name": t.name,
            "blueprint": t.blueprint_json,
            "analyzed_at": t.blueprint_analyzed_at,
        }
        for t in templates
    ]


# --- Copy Generation Router ---
copy_generation_router = APIRouter()


class CopyGenerationRequest(BaseModel):
    brand: Dict[str, Any]
    product: Dict[str, Any]
    profile: Dict[str, Any]
    template: Optional[Dict[str, Any]] = None
    variationCount: int = Field(default=3, ge=1, le=10)
    campaignDetails: Dict[str, str]
    customPrompt: Optional[str] = None


class FieldRegenerationRequest(BaseModel):
    field: str
    currentValue: str
    brand: Dict[str, Any]
    product: Dict[str, Any]
    profile: Dict[str, Any]
    template: Optional[Dict[str, Any]] = None
    campaignDetails: Dict[str, str]


def _build_copy_prompt(request: CopyGenerationRequest) -> str:
    if request.customPrompt:
        return request.customPrompt
    count = request.variationCount
    product_desc = request.product.get("description")
    desc_line = f"Description: {product_desc}" if product_desc else ""
    design_style = (
        request.template.get("design_style", "Modern and clean")
        if request.template
        else "Modern and clean"
    )
    return f"""You are an expert ad copywriter. Generate {count} variations of ad copy for a Facebook and Instagram ad campaign.

BRAND VOICE: {request.brand.get('voice', 'Professional and friendly')}

PRODUCT: {request.product.get('name')}
{desc_line}

TARGET AUDIENCE:
- Demographics: {request.profile.get('demographics', 'General audience')}
- Pain Points: {request.profile.get('pain_points', 'Not specified')}
- Goals: {request.profile.get('goals', 'Not specified')}

CAMPAIGN DETAILS:
- Offer: {request.campaignDetails.get('offer')}
- Key Messaging: {request.campaignDetails.get('messaging')}

TEMPLATE STYLE: {design_style}

BODY COPY STYLES (vary across variations):
1. BULLET POINTS WITH EMOJIS: Use 2-4 concise benefit bullets with leading icons.
2. EMOTIONAL STORYTELLING: Narrative copy between 150 and 200 characters that builds urgency.

INSTRUCTIONS:
Generate {count} distinct variations. Mix both body copy styles across variations:
1. Match the brand voice consistently
2. Address the audience pain points and goals
3. Incorporate the campaign offer and key messaging
4. Keep headlines under 40 characters
5. Keep bullet-point body copy under 125 characters
6. Keep storytelling body copy under 200 characters
7. Keep CTAs under 20 characters

Return ONLY valid JSON in this exact format:
{{
  "variations": [
    {{
      "headline": "Short, punchy headline",
      "body": "Compelling body copy",
      "cta": "Action CTA"
    }}
  ]
}}"""


@copy_generation_router.post("/generate")
@limiter.limit("20/minute")
async def generate_copy(
    payload: CopyGenerationRequest,
    request: Request = None,
    _current_user: User = Depends(require_permission("ads:write")),
    db: Session = Depends(get_db),
):
    key_fn = _shim("app.api.v1.copy_generation", "require_provider_key", require_provider_key)
    gen_fn = _shim("app.api.v1.copy_generation", "generate_gemini_text", generate_gemini_text)
    capture_fn = _shim("app.api.v1.copy_generation", "capture_exception", capture_exception)

    key_fn("gemini", db)
    try:
        prompt = _build_copy_prompt(payload)
        response_text = (await gen_fn(prompt, db)).strip()
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        if response_text.startswith("```"):
            response_text = response_text[3:]
        if response_text.endswith("```"):
            response_text = response_text[:-3]
        return json.loads(response_text.strip())
    except json.JSONDecodeError as exc:
        capture_fn(
            exc,
            "copy_generation.generate_copy",
            message="The provider returned unusable copy.",
        )
        raise HTTPException(
            status_code=502,
            detail="The provider returned unusable copy. Try adjusting the prompt.",
        ) from None
    except InstallationError:
        raise
    except Exception as exc:
        capture_fn(exc, "copy_generation.generate_copy", message="Copy generation failed.")
        raise HTTPException(
            status_code=502,
            detail="The provider returned unusable copy. Try adjusting the prompt.",
        ) from None


@copy_generation_router.post("/regenerate-field")
@limiter.limit("30/minute")
async def regenerate_field(
    payload: FieldRegenerationRequest,
    request: Request = None,
    _current_user: User = Depends(require_permission("ads:write")),
    db: Session = Depends(get_db),
):
    key_fn = _shim("app.api.v1.copy_generation", "require_provider_key", require_provider_key)
    gen_fn = _shim("app.api.v1.copy_generation", "generate_gemini_text", generate_gemini_text)
    capture_fn = _shim("app.api.v1.copy_generation", "capture_exception", capture_exception)

    key_fn("gemini", db)
    try:
        field_prompts = {
            "headline": "Generate a new headline (under 40 characters)",
            "body": "Generate new body copy (under 125 characters for bullets, or up to 200 for storytelling)",
            "cta": "Generate a new call-to-action (under 20 characters)",
        }
        prompt = f"""You are an expert ad copywriter. {field_prompts.get(payload.field, 'Generate new copy')}.

BRAND VOICE: {payload.brand.get('voice', 'Professional and friendly')}
PRODUCT: {payload.product.get('name')}
TARGET AUDIENCE: {payload.profile.get('demographics', 'General audience')}
CAMPAIGN: {payload.campaignDetails.get('offer')}

Current {payload.field}: {payload.currentValue}

Generate a DIFFERENT, fresh variation matching the brand voice and character limits.
Return ONLY the new {payload.field} text, nothing else."""

        response_text = await gen_fn(prompt, db)
        new_value = response_text.strip().strip('"').strip("'")
        return {"newValue": new_value}
    except InstallationError:
        raise
    except Exception as exc:
        capture_fn(
            exc, "copy_generation.regenerate_field", message="Field regeneration failed."
        )
        raise HTTPException(
            status_code=502,
            detail="The provider returned unusable copy. Try adjusting the prompt.",
        ) from None
