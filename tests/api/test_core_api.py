"""Core health, model config, history, and signed image proxy API tests.

Reading order:
1. Health, model configuration, and generation history endpoints.
2. Signed image proxy local, traversal-blocking, and production GCS endpoints.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.db.database import FirestoreManager
from app.dependencies import get_storage_service
from app.main import app
from app.services.storage_service import StorageService
from app.utils.image_signing import build_signed_image_url


def test_health_endpoint(api_client: TestClient) -> None:
    """Verify `/health` returns 200 OK and expected application title."""
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "Art Director" in response.json()["title"] or "API" in response.json()["title"]


def test_models_config_endpoint(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `/api/models/config` returns allowed vision and imagen models with defaults."""
    monkeypatch.delenv("VISION_MODEL", raising=False)
    monkeypatch.delenv("IMAGEN_MODEL", raising=False)
    monkeypatch.setattr("app.api.config.get_settings", lambda: Settings(_env_file=None))

    response = api_client.get("/api/models/config")
    assert response.status_code == 200
    data = response.json()
    assert "available_vision_models" in data
    assert "available_imagen_models" in data
    assert "gemini-4-hydrogen" in data["available_vision_models"]
    assert "gemini-3.5-flash-lite" in data["available_vision_models"]
    assert "gemini-3.7-flash" not in data["available_vision_models"]
    assert "gemini-nano-banana-3" in data["available_imagen_models"]
    assert "gemini-nano-banana-2.1" in data["available_imagen_models"]
    assert "gemini-3-pro-image" in data["available_imagen_models"]
    assert "gemini-3.1-flash-lite-image" in data["available_imagen_models"]
    assert "gemini-3.1-flash-image" not in data["available_imagen_models"]
    assert data["default_vision_model"] == "gemini-4-hydrogen"
    assert data["default_imagen_model"] == "gemini-nano-banana-3"
    assert "inpaint_model" not in data


def test_history_endpoint_empty(api_client: TestClient) -> None:
    """Verify `/api/history` returns an empty list when no generations exist."""
    res = api_client.get("/api/history")
    assert res.status_code == 200
    assert res.json() == {"generations": []}


def test_history_endpoint_populated(
    api_client: TestClient,
    db_manager: FirestoreManager,
) -> None:
    """Verify `/api/history` returns persisted generation records for the user."""
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_1001",
            "prompt": "Luxury haute couture gown",
            "cost_usd": 0.04,
            "tokens": 1500,
        },
    )

    res = api_client.get("/api/history")
    assert res.status_code == 200
    items = res.json()["generations"]
    assert len(items) == 1
    assert items[0]["id"] == "gen_1001"


def test_image_proxy_serves_local_file(tmp_path: Path) -> None:
    """Verify signed `/api/images/...` requests serve local assets with safe headers."""
    storage_dir = str(tmp_path)
    test_gen_dir = os.path.join(storage_dir, "local_dev_user", "generations")
    os.makedirs(test_gen_dir, exist_ok=True)
    img_file = os.path.join(test_gen_dir, "test_img.png")
    with open(img_file, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\nfake_png_data")

    storage_service = StorageService(bucket=None, environment="local", storage_dir=storage_dir)
    app.dependency_overrides[get_storage_service] = lambda: storage_service
    with TestClient(app) as client:
        signed_url = build_signed_image_url("local_dev_user/generations/test_img.png")
        res = client.get(signed_url)

    assert res.status_code == 200
    assert res.content == b"\x89PNG\r\n\x1a\nfake_png_data"
    assert res.headers["content-type"] == "image/png"
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert "private, max-age=" in res.headers.get("cache-control", "")


def test_image_proxy_rejects_unsigned_and_traversal(tmp_path: Path) -> None:
    """Verify unsigned image URLs and path-traversal attempts are rejected."""
    storage_service = StorageService(bucket=None, environment="local", storage_dir=str(tmp_path))
    app.dependency_overrides[get_storage_service] = lambda: storage_service
    with TestClient(app) as client:
        assert client.get("/api/images/local_dev_user/generations/test_img.png").status_code == 403
        assert client.get("/api/images//etc/passwd").status_code == 400
        assert client.get("/api/images/local_dev_user/../secret.png").status_code in (400, 403)


def test_image_proxy_serves_cloud_storage_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify production image proxy streams blob bytes from Cloud Storage."""
    settings = get_settings()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.exists.return_value = True
    fake_blob.download_as_bytes.return_value = b"\x89PNG\r\n\x1a\nfake_cloud_png"
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="production", storage_dir="/tmp/nonexistent")

    app.dependency_overrides[get_storage_service] = lambda: storage_service
    with TestClient(app) as client:
        signed_url = build_signed_image_url("prod_user/generations/cloud_img.png")
        res = client.get(signed_url)

    assert res.status_code == 200
    assert res.content == b"\x89PNG\r\n\x1a\nfake_cloud_png"
    assert res.headers["content-type"] == "image/png"
    assert "private, max-age=" in res.headers.get("cache-control", "")


def test_image_proxy_returns_404_when_cloud_blob_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify production image proxy returns 404 when the GCS blob does not exist."""
    settings = get_settings()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.exists.return_value = False
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="production", storage_dir="/tmp/nonexistent")

    app.dependency_overrides[get_storage_service] = lambda: storage_service
    with TestClient(app) as client:
        signed_url = build_signed_image_url("prod_user/generations/missing.png")
        res = client.get(signed_url)

    assert res.status_code == 404
    assert "Image not found on cloud storage" in res.json()["detail"]
