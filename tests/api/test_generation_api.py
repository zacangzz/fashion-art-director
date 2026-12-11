"""Generation, fine-tuning, and canvas inpainting API endpoint tests.

Reading order:
1. `POST /api/generate` and `POST /api/generate/fine-tune` route tests.
2. `POST /api/inpaint` explicit and default model route tests.
"""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.dependencies import get_generation_service
from app.main import app
from fakes import make_png_bytes


def test_generate_image_endpoint(api_client: TestClient) -> None:
    """Verify `POST /api/generate` delegates chips and seed config to GenerationService."""
    payload = {
        "moodboard_id": "mb_12345",
        "chips": [
            {
                "id": "chip_1",
                "category": "subject_details",
                "label": "vintage leather jacket",
                "enabled": True,
                "locked": False,
                "weight": 1.0,
                "isCustom": False,
            },
            {
                "id": "chip_2",
                "category": "lighting",
                "label": "neon rim lighting",
                "enabled": True,
                "locked": False,
                "weight": 1.2,
                "isCustom": False,
            },
        ],
        "seed_mode": "locked",
        "seed": 4289102,
        "negative_prompt": "blurry, low quality",
        "aspect_ratio": "1:1",
    }

    mock_gen = MagicMock()
    mock_gen.generate_image.return_value = {
        "generation_id": "gen_55667788",
        "created_at": "2026-08-23T22:51:30Z",
        "compiled_prompt": "vintage leather jacket. (neon rim lighting:1.2)",
        "seed": 4289102,
        "master_image_url": "/api/images/gen_55667788_master.png",
        "resolution": {"width": 1440, "height": 1440},
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen

    response = api_client.post("/api/generate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["generation_id"] == "gen_55667788"
    assert data["compiled_prompt"] == "vintage leather jacket. (neon rim lighting:1.2)"
    assert data["seed"] == 4289102


def test_fine_tune_endpoint(api_client: TestClient) -> None:
    """Verify `POST /api/generate/fine-tune` returns child generation metadata."""
    mock_gen = MagicMock()
    mock_gen.fine_tune_generation.return_value = {
        "generation_id": "gen_child_01",
        "parent_id": "gen_base_01",
        "seed": 999,
        "compiled_prompt": "Refined prompt",
        "negative_prompt": "blurry",
        "image_url": "/api/images/gen_child_01_master.png",
        "created_at": "2026-08-24T00:00:00Z",
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen

    payload = {
        "parent_id": "gen_base_01",
        "schema_data": {"narrative": "Refined direction"},
        "seed": 999,
    }
    response = api_client.post("/api/generate/fine-tune", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["generation_id"] == "gen_child_01"
    assert data["parent_id"] == "gen_base_01"


def test_inpaint_endpoint_success(api_client: TestClient) -> None:
    """Verify `POST /api/inpaint` forwards image, mask, and explicit `imagen_model`."""
    img_bytes = make_png_bytes(100, 100, color=(0, 0, 255))
    mask_bytes = make_png_bytes(100, 100, color=(0, 0, 255))

    mock_gen = MagicMock()
    mock_gen.inpaint_region.return_value = {
        "generation_id": "gen_inpaint_12345678",
        "parent_id": "gen_base_11223344",
        "seed": 4289102,
        "compiled_prompt": "[Inpaint Edit] change jacket to navy blue",
        "negative_prompt": "blurry, low quality",
        "image_url": "/api/images/gen_inpaint_12345678_master.png",
        "mask_url": "/api/images/gen_inpaint_12345678_mask.png",
        "mask_stats": {
            "width": 100,
            "height": 100,
            "total_pixels": 10000,
            "masked_pixels": 500,
            "coverage_percentage": 5.0,
            "bounding_box": {"min_x": 10, "min_y": 10, "max_x": 30, "max_y": 30, "width": 21, "height": 21},
        },
        "created_at": "2026-08-25T12:00:00Z",
        "aspect_ratio": "16:9",
        "resolution": {"width": 3840, "height": 2160},
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen

    files = {
        "image": ("source.png", img_bytes, "image/png"),
        "mask": ("mask.png", mask_bytes, "image/png"),
    }
    data = {
        "prompt": "change jacket to navy blue",
        "generation_id": "gen_base_11223344",
        "seed": "4289102",
        "aspect_ratio": "16:9",
        "imagen_model": "gemini-nano-banana-2.1",
    }
    response = api_client.post("/api/inpaint", files=files, data=data)
    assert response.status_code == 200
    res_json = response.json()
    assert res_json["generation_id"] == "gen_inpaint_12345678"
    assert res_json["parent_id"] == "gen_base_11223344"
    assert mock_gen.inpaint_region.call_args.kwargs["imagen_model"] == "gemini-nano-banana-2.1"


def test_inpaint_endpoint_defaults_to_imagen_model(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `POST /api/inpaint` defaults `imagen_model` to configured `IMAGEN_MODEL`."""
    img_bytes = make_png_bytes(100, 100, color=(0, 0, 255))
    mask_bytes = make_png_bytes(100, 100, color=(0, 0, 255))
    mock_gen = MagicMock()
    mock_gen.inpaint_region.return_value = {
        "generation_id": "gen_inpaint_default",
        "parent_id": "gen_base_11223344",
        "seed": 4289102,
        "compiled_prompt": "[Inpaint Edit] change jacket",
        "negative_prompt": "blurry",
        "image_url": "/api/images/gen_inpaint_default_master.png",
        "mask_url": "/api/images/gen_inpaint_default_mask.png",
        "mask_stats": {"width": 100, "height": 100, "total_pixels": 10000, "masked_pixels": 100, "coverage_percentage": 1.0},
        "created_at": "2026-08-25T12:00:00Z",
        "aspect_ratio": "16:9",
        "resolution": {"width": 3840, "height": 2160},
    }
    app.dependency_overrides[get_generation_service] = lambda: mock_gen
    monkeypatch.setattr("app.api.inpaint.get_settings", lambda: Settings(_env_file=None))

    response = api_client.post(
        "/api/inpaint",
        files={
            "image": ("source.png", img_bytes, "image/png"),
            "mask": ("mask.png", mask_bytes, "image/png"),
        },
        data={"prompt": "change jacket"},
    )
    assert response.status_code == 200
    assert mock_gen.inpaint_region.call_args.kwargs["imagen_model"] == "gemini-nano-banana-3"
