"""Bounded, magic-byte-verified upload parsing to prevent OOM and stored XSS."""

from typing import Set, Tuple
from fastapi import HTTPException, UploadFile, status

DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MiB
_CHUNK_SIZE = 1024 * 1024

ALLOWED_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})
ALLOWED_MOODBOARD_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "application/pdf"})

_MIME_TO_SAFE_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "application/pdf": "pdf",
}


def detect_verified_mime(data: bytes) -> str:
    """Detects MIME type strictly from file header magic bytes; raises ValueError if unknown."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    raise ValueError("Unrecognized or unsupported binary file header.")


def read_validated_upload(
    file: UploadFile,
    *,
    allowed_mimes: Set[str] | frozenset[str] = ALLOWED_IMAGE_MIMES,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> Tuple[bytes, str, str]:
    """
    Reads an UploadFile up to `max_bytes`, verifies magic bytes against `allowed_mimes`,
    and returns `(data, verified_mime, safe_extension)`.
    Raises HTTP 400 on invalid/empty content and HTTP 413 if `max_bytes` is exceeded.
    """
    declared_mime = (file.content_type or "").split(";", 1)[0].strip().lower()
    if declared_mime and declared_mime not in allowed_mimes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported format '{declared_mime}'. Allowed formats: PNG, JPEG, WebP"
            + (", PDF." if "application/pdf" in allowed_mimes else "."),
        )

    chunks = []
    total = 0
    while True:
        chunk = file.file.read(_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded file exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    try:
        verified_mime = detect_verified_mime(data)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid uploaded file contents: {exc}",
        ) from exc

    if verified_mime not in allowed_mimes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file content '{verified_mime}'.",
        )

    return data, verified_mime, _MIME_TO_SAFE_EXT[verified_mime]
