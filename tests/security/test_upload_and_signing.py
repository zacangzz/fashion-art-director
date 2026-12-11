"""Security tests for upload validation, HMAC image signing, path traversal, and HTTP middleware.

Reading order:
1. Shared dependency override and multipart upload helpers (`_override_upload_services`, `_post_upload`).
2. Upload MIME, magic-byte, XSS spoofing, empty-file, and 20 MiB size-limit tests.
3. HMAC image URL signing expiry, tamper, traversal, and SVG header-hardening tests.
4. Wardrobe/prop source-image path-traversal and Request-ID/CORS middleware tests.
"""

import io
import time
from typing import Dict, List, Tuple
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.dependencies import (
    get_generation_service,
    get_prop_service,
    get_vision_service,
    get_wardrobe_service,
)
from app.main import app
from app.services.storage_service import StorageService
from app.utils.image_signing import (
    build_signed_image_url,
    normalize_storage_path,
    sign_storage_path,
    verify_signed_image_url,
)
from app.utils.upload_utils import read_validated_upload


def _override_upload_services() -> None:
    """Stub AI and domain services so validation tests do not touch default storage."""
    app.dependency_overrides[get_vision_service] = lambda: MagicMock()
    app.dependency_overrides[get_wardrobe_service] = lambda: MagicMock()
    app.dependency_overrides[get_prop_service] = lambda: MagicMock()
    app.dependency_overrides[get_generation_service] = lambda: MagicMock()


def _post_upload(
    api_client: TestClient,
    route: str,
    payload: bytes,
    content_type: str,
    filename: str,
    valid_png: bytes,
    *,
    inpaint_target: str = "image",
) -> httpx.Response:
    """Send a multipart upload request matching the target route field schema."""
    if route == "/api/moodboard/analyze":
        files: List[Tuple[str, Tuple[str, bytes, str]]] = [
            ("files", (filename, payload, content_type)),
        ]
        return api_client.post(route, files=files)

    if route == "/api/inpaint":
        files_map: Dict[str, Tuple[str, bytes, str]] = {
            "image": ("image.png", valid_png, "image/png"),
            "mask": ("mask.png", valid_png, "image/png"),
        }
        files_map[inpaint_target] = (filename, payload, content_type)
        return api_client.post(route, files=files_map, data={"prompt": "Edit studio background"})

    return api_client.post(route, files={"file": (filename, payload, content_type)})


def test_upload_rejects_spoofed_mime_xss_and_empty_files(
    api_client: TestClient,
    sample_png_bytes: bytes,
) -> None:
    """Reject SVG XSS payloads and empty files declared as PNG with HTTP 400."""
    _override_upload_services()
    xss_svg = b"<svg><script>alert(1)</script></svg>"
    upload_routes = (
        "/api/moodboard/analyze",
        "/api/backgrounds/upload",
        "/api/wardrobe/upload",
        "/api/props/upload-single",
        "/api/inpaint",
    )

    for route in upload_routes:
        xss_res = _post_upload(
            api_client,
            route,
            xss_svg,
            "image/png",
            "payload.png",
            sample_png_bytes,
        )
        assert xss_res.status_code == 400, f"Expected 400 for XSS SVG on {route}, got {xss_res.status_code}"

        empty_res = _post_upload(
            api_client,
            route,
            b"",
            "image/png",
            "empty.png",
            sample_png_bytes,
        )
        assert empty_res.status_code == 400, f"Expected 400 for empty file on {route}, got {empty_res.status_code}"

    # Also verify `/api/inpaint` rejects spoofed or empty mask uploads when image is valid.
    bad_mask_res = _post_upload(
        api_client,
        "/api/inpaint",
        xss_svg,
        "image/png",
        "mask.png",
        sample_png_bytes,
        inpaint_target="mask",
    )
    assert bad_mask_res.status_code == 400

    empty_mask_res = _post_upload(
        api_client,
        "/api/inpaint",
        b"",
        "image/png",
        "mask.png",
        sample_png_bytes,
        inpaint_target="mask",
    )
    assert empty_mask_res.status_code == 400


def test_upload_rejects_pdf_on_image_only_routes_and_oversized_files(
    api_client: TestClient,
    sample_png_bytes: bytes,
) -> None:
    """Reject PDFs on image-only routes with 400 and reject oversized files with 413."""
    _override_upload_services()
    pdf_bytes = b"%PDF-1.5\n1 0 obj\n<<>>\nendobj\n"
    image_only_routes = (
        "/api/backgrounds/upload",
        "/api/wardrobe/upload",
        "/api/props/upload-single",
        "/api/moodboard/upload-direct-photo",
        "/api/inpaint",
    )

    for route in image_only_routes:
        for declared_mime in ("application/pdf", "image/png"):
            res = _post_upload(
                api_client,
                route,
                pdf_bytes,
                declared_mime,
                "document.pdf" if declared_mime == "application/pdf" else "spoofed.png",
                sample_png_bytes,
            )
            assert res.status_code == 400, (
                f"Expected 400 for PDF ({declared_mime}) on {route}, got {res.status_code}"
            )

    oversized_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * (20 * 1024 * 1024)
    oversized_res = api_client.post(
        "/api/backgrounds/upload",
        files={"file": ("oversized.png", oversized_png, "image/png")},
    )
    assert oversized_res.status_code == 413

    small_limit_upload = UploadFile(
        file=io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"\x00" * 2048),
        filename="too_large.png",
        headers=Headers({"content-type": "image/png"}),
    )
    with pytest.raises(HTTPException) as exc_info:
        read_validated_upload(small_limit_upload, max_bytes=1024)
    assert exc_info.value.status_code == 413


def test_image_signing_rejects_expired_tampered_and_traversal_urls(
    api_client: TestClient,
    storage_service: StorageService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify expired, tampered, and traversal image URLs fail and non-images serve safely."""
    past_now = int(time.time()) - 11
    with monkeypatch.context() as ctx:
        ctx.setattr("app.utils.image_signing.time.time", lambda: past_now)
        expired_exp, expired_sig = sign_storage_path("user_a/generations/a.png", ttl_seconds=1)

    assert expired_exp <= int(time.time()) - 10
    assert verify_signed_image_url("user_a/generations/a.png", expired_exp, expired_sig) is False
    expired_res = api_client.get(
        f"/api/images/user_a/generations/a.png?exp={expired_exp}&sig={expired_sig}"
    )
    assert expired_res.status_code == 403

    valid_exp, valid_sig = sign_storage_path("user_a/generations/a.png")
    assert verify_signed_image_url("user_b/generations/b.png", valid_exp, valid_sig) is False
    tampered_res = api_client.get(
        f"/api/images/user_b/generations/b.png?exp={valid_exp}&sig={valid_sig}"
    )
    assert tampered_res.status_code == 403

    bad_paths = (
        "",
        "../secret.png",
        "user_a/../../etc/passwd",
        "user_a/./secret.png",
        "/etc/passwd",
        "user_a\x00secret.png",
        "user_a\\secret.png",
    )
    for bad_path in bad_paths:
        with pytest.raises(ValueError):
            normalize_storage_path(bad_path)

    traversal_urls = (
        "/api/images/..%2F..%2Fsecret.png?exp=9999999999&sig=invalid",
        "/api/images/user_a%5Csecret.png?exp=9999999999&sig=invalid",
        "/api/images/user_a%2F.%2Fsecret.png?exp=9999999999&sig=invalid",
        "/api/images/user_a%00secret.png?exp=9999999999&sig=invalid",
    )
    for url in traversal_urls:
        res = api_client.get(url)
        assert res.status_code == 400, f"Expected 400 for traversal URL '{url}', got {res.status_code}"

    saved_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="test",
        filename="payload.svg",
        data=b"<svg><script>alert(1)</script></svg>",
        content_type="image/svg+xml",
    )
    signed_svg_url = build_signed_image_url(saved_path)
    svg_res = api_client.get(signed_svg_url)
    assert svg_res.status_code == 200
    assert svg_res.headers["content-type"].split(";")[0].strip() == "application/octet-stream"
    assert svg_res.headers["x-content-type-options"] == "nosniff"


def test_source_image_routes_reject_path_traversal(api_client: TestClient) -> None:
    """Verify wardrobe and prop source-image endpoints reject encoded traversal paths."""
    handler_rejected_routes = (
        "/api/wardrobe/sources/..%5Csecret.png",
        "/api/wardrobe/sources/%2e%2e",
        "/api/props/sources/..%5Csecret.png",
        "/api/props/sources/%2e%2e",
    )
    for route in handler_rejected_routes:
        res = api_client.get(route)
        assert res.status_code == 400, f"Expected 400 for '{route}', got {res.status_code}"

    # Starlette decodes `%2F` to `/` before matching `{filename}`, rejecting multi-segment paths with 404.
    slash_encoded_routes = (
        "/api/wardrobe/sources/..%2F..%2Fsecret.png",
        "/api/props/sources/..%2F..%2Fsecret.png",
    )
    for route in slash_encoded_routes:
        res = api_client.get(route)
        assert res.status_code in (400, 404), f"Expected 400/404 for '{route}', got {res.status_code}"


def test_request_id_middleware_and_cors_allowlist(api_client: TestClient) -> None:
    """Verify Request-ID echoing/generation and CORS origin allowlist enforcement."""
    custom_res = api_client.get("/health", headers={"X-Request-ID": "req_custom_trace_99"})
    assert custom_res.status_code == 200
    assert custom_res.headers.get("x-request-id") == "req_custom_trace_99"

    generated_res = api_client.get("/health")
    assert generated_res.status_code == 200
    assert generated_res.headers.get("x-request-id", "").startswith("req_")

    allowed_cors_res = api_client.options(
        "/health",
        headers={
            "Origin": "https://ai-art-director-prod.web.app",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed_cors_res.status_code == 200
    assert allowed_cors_res.headers.get("access-control-allow-origin") == "https://ai-art-director-prod.web.app"
    assert allowed_cors_res.headers.get("access-control-allow-credentials") == "true"

    disallowed_cors_res = api_client.options(
        "/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in disallowed_cors_res.headers
