"""StorageService upload, download, signed URL, path traversal, and delete tests.

Reading order:
1. Local-disk upload, PIL upload, missing blob error, and deletion tests.
2. Signed URL generation (`production` mode) and path-traversal guard tests.
"""

import io

import pytest
from PIL import Image

from app.services.storage_service import StorageService
from fakes import FakeBucket


def test_storage_upload_and_download(storage_service: StorageService) -> None:
    """Verify raw bytes upload and download round-trip in isolated local storage."""
    data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 1024
    path = storage_service.upload_bytes(
        user_id="user_123",
        category="moodboards",
        filename="mb_test_0.png",
        data=data,
        content_type="image/png",
    )
    assert path == "user_123/moodboards/mb_test_0.png"
    assert storage_service.download_bytes(path) == data


def test_storage_upload_pil_image(storage_service: StorageService) -> None:
    """Verify PIL image upload encodes PNG and preserves dimensions."""
    img = Image.new("RGB", (100, 100), color=(255, 0, 0))
    path = storage_service.upload_pil_image(
        user_id="user_456",
        category="generations",
        filename="gen_test.png",
        image=img,
        format="PNG",
    )
    assert path == "user_456/generations/gen_test.png"

    downloaded_img = Image.open(io.BytesIO(storage_service.download_bytes(path)))
    assert downloaded_img.size == (100, 100)
    assert downloaded_img.format == "PNG"


def test_storage_missing_blob_raises_404(storage_service: StorageService) -> None:
    """Verify downloading an absent path raises `FileNotFoundError`."""
    with pytest.raises(FileNotFoundError):
        storage_service.download_bytes("nonexistent/path/image.png")


def test_storage_signed_url_generation(fake_bucket: FakeBucket) -> None:
    """Verify production signed URLs include expiry and HMAC signature query params."""
    prod_service = StorageService(bucket=fake_bucket, environment="production")
    url = prod_service.get_signed_download_url("user_123/generations/test.png", expiration_minutes=60)
    assert url.startswith("/api/images/user_123/generations/test.png?")
    assert "exp=" in url
    assert "sig=" in url


def test_storage_blocks_path_traversal(storage_service: StorageService) -> None:
    """Verify absolute paths and `..` segments are rejected with `ValueError`."""
    with pytest.raises(ValueError):
        storage_service.get_local_file_path("/etc/passwd")
    with pytest.raises(ValueError):
        storage_service.download_bytes("/etc/passwd")
    with pytest.raises(ValueError):
        storage_service.download_bytes("../secret.png")


def test_storage_delete_file(storage_service: StorageService) -> None:
    """Verify file deletion returns True once and False when already absent."""
    path = storage_service.upload_bytes("user_123", "test", "file.txt", b"hello", "text/plain")
    assert storage_service.delete_file(path) is True
    assert storage_service.delete_file(path) is False
