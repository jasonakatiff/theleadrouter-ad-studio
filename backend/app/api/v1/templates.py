import asyncio
import os
from pathlib import Path
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.uploads import ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE, UPLOAD_DIR
from app.core.deps import get_current_active_user, require_permission
from app.core.rate_limit import limiter
from app.database import get_db
from app.models import User, WinningAd as WinningAdModel
from app.schemas.template import WinningAd

router = APIRouter()


def _is_valid_image_signature(ext: str, header: bytes) -> bool:
    return {
        ".png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": header.startswith(b"\xff\xd8\xff"),
        ".jpeg": header.startswith(b"\xff\xd8\xff"),
        ".gif": header.startswith((b"GIF87a", b"GIF89a")),
        ".webp": len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP",
    }.get(ext, False)

@router.get("/", response_model=List[WinningAd])
def read_winning_ads(
    search: Optional[str] = None,
    category: Optional[str] = None,
    style: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    query = db.query(WinningAdModel)
    
    if category:
        query = query.filter(WinningAdModel.template_category == category)
    if style:
        query = query.filter(WinningAdModel.design_style == style)
    
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            (WinningAdModel.name.ilike(search_term)) |
            (WinningAdModel.tags.ilike(search_term)) |
            (WinningAdModel.product_name.ilike(search_term))
        )
    
    return query.all()

@router.get("/filters")
def read_template_filters(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    categories = db.query(WinningAdModel.template_category).distinct().filter(WinningAdModel.template_category != None).all()
    styles = db.query(WinningAdModel.design_style).distinct().filter(WinningAdModel.design_style != None).all()
    
    return {
        "categories": [c[0] for c in categories],
        "styles": [s[0] for s in styles]
    }

@router.get("/{id}/preview", response_model=WinningAd)
def read_template_preview(
    id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user)
):
    template = db.query(WinningAdModel).filter(WinningAdModel.id == id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return template

MAX_TEMPLATE_UPLOAD_FILES = 20


def _write_template_bytes(file_path: Path, content: bytes) -> None:
    with file_path.open("xb") as buffer:
        buffer.write(content)


@router.post("/upload")
@limiter.limit("20/minute")
async def upload_winning_ad(
    request: Request,
    images: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("templates:write")),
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

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    written_paths: List[Path] = []
    saved_ads: List[WinningAdModel] = []
    try:
        for safe_name, ext, content in validated:
            filename = f"template_{uuid.uuid4()}{ext}"
            file_path = UPLOAD_DIR / filename

            await asyncio.to_thread(_write_template_bytes, file_path, content)
            written_paths.append(file_path)

            new_ad = WinningAdModel(
                name=safe_name,
                image_url=f"/uploads/{filename}",
                filename=filename,
                template_category="Uploaded",
                design_style="Unknown",
            )
            db.add(new_ad)
            saved_ads.append(new_ad)

        db.commit()
        for ad in saved_ads:
            db.refresh(ad)
    except Exception:
        db.rollback()
        for file_path in written_paths:
            file_path.unlink(missing_ok=True)
        raise

    return {"message": f"Successfully uploaded {len(saved_ads)} templates", "ads": saved_ads}
