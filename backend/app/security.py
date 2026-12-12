"""Security utilities: sliding-window rate limiting and safe image upload validation."""

import hmac
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Deque, Dict, Optional, Tuple

from fastapi import Header, HTTPException, Request, UploadFile, status

from .config import get_settings

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


class InMemoryRateLimiter:
    """Lightweight sliding-window IP rate limiter."""

    def __init__(self) -> None:
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        bucket = self._buckets[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait briefly before trying again.",
            )
        bucket.append(now)


rate_limiter = InMemoryRateLimiter()


def enforce_read_rate_limit(request: Request) -> None:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"read:{client_ip}", limit=settings.rate_limit_per_minute, window_seconds=60)


def enforce_write_rate_limit(request: Request) -> None:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"write:{client_ip}", limit=settings.write_rate_limit_per_minute, window_seconds=60)


def enforce_push_rate_limit(request: Request) -> None:
    client_ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"push:{client_ip}", limit=20, window_seconds=60)


def verify_push_admin_token(
    x_push_admin_token: Optional[str] = Header(default=None, alias="X-Push-Admin-Token"),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Require configured PUSH_ADMIN_TOKEN for manual broadcast push endpoints."""
    settings = get_settings()
    expected = (settings.push_admin_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Broadcast push dispatch is disabled until PUSH_ADMIN_TOKEN is configured in backend environment variables.",
        )
    candidate = (x_push_admin_token or "").strip()
    if not candidate and authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
    if not candidate or not hmac.compare_digest(candidate, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing push authorization token.",
        )


def _detect_image_type(content: bytes) -> str:
    """Verify magic bytes for PNG, JPEG, or WEBP without trusting client headers."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    return ""


async def save_validated_image(upload: UploadFile) -> str:
    """Validate an uploaded hazard photo and persist it safely with a random UUID filename."""
    settings = get_settings()
    original_name = Path(upload.filename or "").name
    ext = Path(original_name).suffix.lower()

    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Allowed types: PNG, JPG, JPEG, WEBP.",
        )

    data = await upload.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )

    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Image exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
        )

    detected_ext = _detect_image_type(data)
    if not detected_ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match a valid PNG, JPEG, or WEBP image.",
        )

    settings.upload_path.mkdir(parents=True, exist_ok=True)
    safe_filename = f"{uuid.uuid4().hex}{detected_ext}"
    target_path = (settings.upload_path / safe_filename).resolve()

    if settings.upload_path.resolve() not in target_path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload path.")

    target_path.write_bytes(data)
    return safe_filename


def resolve_safe_upload_file(filename: str) -> Tuple[Path, str]:
    """Safely resolve a stored upload filename against path traversal."""
    settings = get_settings()
    clean_name = Path(filename).name
    if clean_name != filename or not clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    target = (settings.upload_path / clean_name).resolve()
    upload_root = settings.upload_path.resolve()
    if upload_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")

    suffix = target.suffix.lower()
    media_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    media_type = media_types.get(suffix, "application/octet-stream")
    return target, media_type
