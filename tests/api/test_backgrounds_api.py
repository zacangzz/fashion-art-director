"""Background reference CRUD and spatial/background `/api/refine` route tests.

Reading order:
1. Background upload, listing, and delete endpoints (`test_upload_and_list_background_api`).
2. Refinement with background reference (`test_refine_with_background_reference_api`).
3. Refinement with 3D spatial staging (`test_api_refine_with_spatial_staging`).
"""

import io
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.db.database import FirestoreManager
from app.dependencies import get_generation_service
from app.main import app
from app.services.storage_service import StorageService
from fakes import make_png_bytes


def test_upload_and_list_background_api(api_client: TestClient) -> None:
    """Verify `/api/backgrounds/upload`, `/api/backgrounds`, and DELETE round-trip."""
    png_bytes = make_png_bytes(320, 240, color=(200, 100, 50))
    files = {"file": ("gallery_setting.png", io.BytesIO(png_bytes), "image/png")}

    upload_res = api_client.post("/api/backgrounds/upload", files=files)
    assert upload_res.status_code == 200
    data = upload_res.json()
    assert data["id"].startswith("bg_")
    assert data["original_filename"] == "gallery_setting.png"
    assert "/api/images/" in data["image_url"]
    assert "/api/images/" in data["thumbnail_url"]

    bg_id = data["id"]

    list_res = api_client.get("/api/backgrounds")
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert list_data["total"] >= 1
    assert any(b["id"] == bg_id for b in list_data["items"])

    del_res = api_client.delete(f"/api/backgrounds/{bg_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "deleted"

    list_res_after = api_client.get("/api/backgrounds")
    assert not any(b["id"] == bg_id for b in list_res_after.json()["items"])


def test_refine_with_background_reference_api(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `POST /api/refine` accepts background reference and harmonization options."""
    sample_png = make_png_bytes()
    storage_service.upload_bytes("test_user", "generations", "parent.png", sample_png)
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_parent_test",
            "user_id": "test_user",
            "master_image_path": "test_user/generations/parent.png",
            "seed": 555555,
            "aspect_ratio": "2:3",
            "compiled_prompt": "Initial baseline model portrait",
        },
    )

    bg_storage_path = storage_service.upload_bytes("test_user", "backgrounds", "bg_sample.png", sample_png)
    db_manager.create_background_reference(
        user_id="test_user",
        bg_data={
            "id": "bg_ref_123",
            "original_filename": "courtyard.png",
            "image_path": bg_storage_path,
            "aspect_ratio": "16:9",
        },
    )

    mock_gen_service = MagicMock()
    mock_gen_service.refine_generation.return_value = {
        "generation_id": "gen_refine_bg_01",
        "parent_id": "gen_parent_test",
        "conversation_id": "conv_test",
        "seed": 555555,
        "prompt": "Set background to modern courtyard",
        "compiled_prompt": "MULTIMODAL BACKGROUND REPLACEMENT ...",
        "negative_prompt": "blurry",
        "image_url": "/api/images/test_user/generations/gen_refine_bg_01_master.png",
        "created_at": "2026-09-01T12:00:00Z",
        "aspect_ratio": "2:3",
        "resolution": {"width": 1440, "height": 2160},
        "background_reference_id": "bg_ref_123",
        "background_harmonization_meta": {
            "perspective_mode": "auto_align",
            "depth_of_field": "cinematic_bokeh",
            "lighting_mode": "harmonize_ambient",
        },
        "cost_usd": 0.04,
        "tokens": 1200,
        "accumulated_cost_usd": 0.08,
        "accumulated_tokens": 2400,
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen_service

    payload = {
        "parent_id": "gen_parent_test",
        "prompt": "Set background to modern courtyard",
        "seed": 555555,
        "seed_mode": "locked",
        "aspect_ratio": "2:3",
        "background_reference_id": "bg_ref_123",
        "perspective_mode": "auto_align",
        "depth_of_field": "cinematic_bokeh",
        "lighting_mode": "harmonize_ambient",
    }

    response = api_client.post("/api/refine", json=payload)
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["generation_id"] == "gen_refine_bg_01"
    assert res_data["background_reference_id"] == "bg_ref_123"
    assert res_data["background_harmonization_meta"]["perspective_mode"] == "auto_align"
    mock_gen_service.refine_generation.assert_called_once()


def test_api_refine_with_spatial_staging(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `POST /api/refine` forwards 3D spatial staging parameters."""
    storage_service.upload_bytes("test_user", "generations", "parent.png", make_png_bytes())
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_p1",
            "user_id": "test_user",
            "master_image_path": "test_user/generations/parent.png",
            "seed": 999,
        },
    )

    mock_gen_service = MagicMock()
    mock_gen_service.refine_generation.return_value = {
        "generation_id": "gen_spatial_child",
        "parent_id": "gen_p1",
        "seed": 999,
        "compiled_prompt": "MASTER PHOTOGRAPHIC SCENE SYNTHESIS ...",
        "negative_prompt": "blurry",
        "image_url": "/api/images/test_user/generations/gen_spatial_child_master.png",
        "created_at": "2026-09-01T12:00:00Z",
        "aspect_ratio": "1.8:1",
        "resolution": {"width": 5504, "height": 3072},
        "background_reference_id": "bg_001",
        "background_harmonization_meta": {
            "spatial_staging": {"subject_x": 0.5, "subject_y": 0.65, "focal_length_mm": 24},
            "vision_spatial_prompt": "Two brothers at window wide shot",
        },
        "cost_usd": 0.1545,
        "tokens": 1700,
        "accumulated_cost_usd": 0.2045,
        "accumulated_tokens": 2700,
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen_service

    payload = {
        "parent_id": "gen_p1",
        "prompt": "Camera facing the window, zoom out",
        "seed": 999,
        "background_reference_id": "bg_001",
        "spatial_staging": {
            "subject_x": 0.5,
            "subject_y": 0.65,
            "camera_angle": "facing_window",
            "focal_length_mm": 24,
            "zoom_level": "wide",
        },
    }

    res = api_client.post("/api/refine", json=payload)
    assert res.status_code == 200
    res_data = res.json()
    assert res_data["generation_id"] == "gen_spatial_child"
    assert res_data["background_harmonization_meta"]["spatial_staging"]["focal_length_mm"] == 24
    mock_gen_service.refine_generation.assert_called_once()
