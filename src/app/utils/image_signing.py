"""HMAC signing and path normalization for `/api/images/` delivery URLs."""

import hashlib
import hmac
import time
from typing import Optional

from app.config import get_settings

_SAFE_MIME_TO_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "application/pdf": "pdf",
}

SAFE_SERVABLE_MIME_TYPES = frozenset(_SAFE_MIME_TO_EXT.keys())


def _get_signing_secret() -> bytes:
    settings = get_settings()
    raw_secret = f"{settings.GEMINI_API_KEY}:{settings.GCP_PROJECT_ID}:image-proxy-v1"
    return hashlib.sha256(raw_secret.encode("utf-8")).digest()


def normalize_storage_path(raw_path: str) -> str:
    """Validates and normalizes a storage key, rejecting traversal or absolute paths."""
    if not raw_path or "\x00" in raw_path or "\\" in raw_path:
        raise ValueError("Invalid storage path.")

    path_only = raw_path.split("?", 1)[0].strip()
    if path_only.startswith("/api/images/"):
        path_only = path_only[len("/api/images/") :]
    elif path_only.startswith("/"):
        raise ValueError("Absolute storage paths are not allowed.")

    clean_path = path_only.lstrip("/")
    if not clean_path:
        raise ValueError("Storage path cannot be empty.")

    parts = clean_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Path traversal segments are not allowed.")

    return "/".join(parts)


def sign_storage_path(storage_path: str, ttl_seconds: int = 3600) -> tuple[int, str]:
    """Computes expiration timestamp and HMAC-SHA256 signature for a normalized storage path."""
    clean_path = normalize_storage_path(storage_path)
    exp = int(time.time()) + max(1, int(ttl_seconds))
    payload = f"{clean_path}:{exp}".encode("utf-8")
    sig = hmac.new(_get_signing_secret(), payload, hashlib.sha256).hexdigest()[:32]
    return exp, sig


def build_signed_image_url(storage_path: Optional[str], ttl_seconds: int = 3600) -> str:
    """Returns a signed `/api/images/{path}?exp=...&sig=...` URL for a storage path."""
    if not storage_path:
        return ""
    raw = str(storage_path).strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw

    try:
        clean_path = normalize_storage_path(raw)
    except ValueError:
        return ""
    exp, sig = sign_storage_path(clean_path, ttl_seconds=ttl_seconds)
    return f"/api/images/{clean_path}?exp={exp}&sig={sig}"


def verify_signed_image_url(
    storage_path: str,
    exp: Optional[int],
    sig: Optional[str],
) -> bool:
    """Verifies expiration and constant-time HMAC signature for `/api/images/` access."""
    if exp is None or not sig:
        return False
    try:
        clean_path = normalize_storage_path(storage_path)
        exp_int = int(exp)
    except (ValueError, TypeError):
        return False

    if exp_int < int(time.time()):
        return False

    payload = f"{clean_path}:{exp_int}".encode("utf-8")
    expected = hmac.new(_get_signing_secret(), payload, hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(expected, str(sig))
