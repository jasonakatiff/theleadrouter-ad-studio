from app.telemetry.runtime import capture_exception
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Request
from fastapi.concurrency import run_in_threadpool
import os
import shutil
import uuid
from typing import BinaryIO, Dict, Union
from pathlib import Path
from app.core.config import settings
from app.core.rate_limit import limiter
from app.models import User
from app.core.deps import require_permission

router = APIRouter()

# Security: Define allowed file types, canonical MIME types, and size limits
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
ALLOWED_VIDEO_EXTENSIONS = {'.mp4', '.mov', '.avi', '.webm'}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | ALLOWED_VIDEO_EXTENSIONS
EXTENSION_TO_MIME = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
    '.mp4': 'video/mp4',
    '.mov': 'video/quicktime',
    '.avi': 'video/x-msvideo',
    '.webm': 'video/webm',
}
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10MB for images
MAX_VIDEO_SIZE = 500 * 1024 * 1024  # 500MB for videos


def _has_valid_magic_bytes(extension: str, signature: bytes) -> bool:
    if extension in {'.jpg', '.jpeg'}:
        return signature.startswith(b'\xff\xd8\xff')
    if extension == '.png':
        return signature.startswith(b'\x89PNG\r\n\x1a\n')
    if extension == '.gif':
        return signature.startswith((b'GIF87a', b'GIF89a'))
    if extension == '.webp':
        return len(signature) >= 12 and signature[:4] == b'RIFF' and signature[8:12] == b'WEBP'
    if extension == '.mp4':
        return len(signature) >= 8 and signature[4:8] == b'ftyp'
    if extension == '.mov':
        return len(signature) >= 8 and signature[4:8] in {b'ftyp', b'moov', b'mdat', b'wide'}
    if extension == '.webm':
        return signature.startswith(b'\x1aE\xdf\xa3')
    if extension == '.avi':
        return len(signature) >= 12 and signature[:4] == b'RIFF' and signature[8:12] == b'AVI '
    return False


# Local upload dir for fallback
UPLOAD_DIR = Path(os.getenv("MEDIA_STORAGE_PATH") or Path(__file__).parent.parent.parent.parent / "uploads")
UPLOAD_DIR = UPLOAD_DIR.resolve()
os.makedirs(UPLOAD_DIR, mode=0o755, exist_ok=True)

# Initialize R2 client if configured
_s3_client = None

def get_s3_client():
    global _s3_client
    if _s3_client is None and settings.r2_enabled:
        import boto3
        _s3_client = boto3.client(
            's3',
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.R2_ACCESS_KEY_ID,
            aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
            region_name='auto'
        )
    return _s3_client


def _upload_to_r2_sync(client, file_data: Union[bytes, BinaryIO], filename: str, content_type: str) -> str:
    if isinstance(file_data, (bytes, bytearray)):
        client.put_object(
            Bucket=settings.R2_BUCKET_NAME,
            Key=filename,
            Body=file_data,
            ContentType=content_type,
        )
    else:
        client.upload_fileobj(
            file_data,
            settings.R2_BUCKET_NAME,
            filename,
            ExtraArgs={"ContentType": content_type},
        )
    return f"{settings.R2_PUBLIC_URL}/{filename}"


async def upload_to_r2(file_data: Union[bytes, BinaryIO], filename: str, content_type: str) -> str:
    """Upload file to Cloudflare R2 and return public URL without blocking the event loop."""
    client = get_s3_client()
    if not client:
        raise HTTPException(status_code=500, detail="R2 storage not configured")

    try:
        return await run_in_threadpool(_upload_to_r2_sync, client, file_data, filename, content_type)
    except Exception as e:
        capture_exception(e, "uploads.upload_to_r2")
        raise HTTPException(status_code=500, detail="Failed to upload file to storage")


def _upload_to_local_sync(file_data: Union[bytes, BinaryIO], filename: str) -> str:
    file_path = UPLOAD_DIR / filename
    try:
        with open(file_path, "wb") as buffer:
            if isinstance(file_data, (bytes, bytearray)):
                buffer.write(file_data)
            else:
                shutil.copyfileobj(file_data, buffer, length=1024 * 1024)
    except OSError:
        file_path.unlink(missing_ok=True)
        raise
    return f"{settings.PUBLIC_API_URL}/uploads/{filename}"


async def upload_to_local(file_data: Union[bytes, BinaryIO], filename: str) -> str:
    """Upload file to local filesystem and return relative URL without blocking the event loop."""
    return await run_in_threadpool(_upload_to_local_sync, file_data, filename)


@router.post("/", response_model=Dict[str, str])
@limiter.limit("30/minute")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(require_permission("ads:write")),
):
    try:
        raw_filename = file.filename or ""
        if not raw_filename or "\x00" in raw_filename:
            raise HTTPException(status_code=400, detail="Invalid filename")

        # Security: Sanitize filename to prevent path traversal
        safe_filename = os.path.basename(raw_filename)
        file_extension = os.path.splitext(safe_filename)[1].lower()

        # Security: Validate file extension
        if file_extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid file type. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            )

        # Determine if video or image
        is_video = file_extension in ALLOWED_VIDEO_EXTENSIONS
        max_size = MAX_VIDEO_SIZE if is_video else MAX_IMAGE_SIZE

        # Security: Validate file size before buffering into memory
        file.file.seek(0, os.SEEK_END)
        file_size = file.file.tell()
        file.file.seek(0)
        if file_size <= 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        if file_size > max_size:
            raise HTTPException(
                status_code=400,
                detail=f"File too large. Maximum size: {max_size / (1024 * 1024)}MB"
            )

        # Security: Validate magic bytes match the claimed extension
        signature = file.file.read(16)
        file.file.seek(0)
        if not _has_valid_magic_bytes(file_extension, signature):
            raise HTTPException(
                status_code=400,
                detail="File contents do not match the selected file type"
            )

        # Generate a unique filename and derive canonical safe Content-Type from extension
        filename = f"{uuid.uuid4()}{file_extension}"
        canonical_mime = EXTENSION_TO_MIME[file_extension]

        # Upload to R2 if configured, otherwise stream locally
        if settings.r2_enabled:
            url = await upload_to_r2(file.file, filename, canonical_mime)
        else:
            url = await upload_to_local(file.file, filename)

        # Return media type along with URL
        media_type = 'video' if is_video else 'image'
        return {"url": url, "media_type": media_type}
    except HTTPException:
        raise
    except Exception as e:
        capture_exception(e, "uploads.upload_file")
        raise HTTPException(status_code=500, detail="Could not upload file")
