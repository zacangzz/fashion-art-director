"""ExportService bundle preset generation and validation tests.

Reading order:
1. Multi-preset ZIP bundle export (`test_export_service_bundle_export_presets`).
2. Unsupported format validation (`test_export_service_rejects_unsupported_format`).
3. End-to-end generation-to-export flow (`test_generation_and_export_flow`).
"""

import io
import json
import zipfile

import pytest

from app.db.database import FirestoreManager
from app.services.export_service import ExportService
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.services.storage_service import StorageService
from fakes import make_mock_interactions_client, make_png_bytes


def test_export_service_bundle_export_presets(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `bundle_export_presets` packages publication presets and `manifest.json`."""
    master_rel_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_test123_master.png",
        data=make_png_bytes(2000, 2000, color=(100, 150, 200)),
        content_type="image/png",
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_test123",
            "parent_id": None,
            "moodboard_id": "mb_456",
            "compiled_prompt": "cinematic realism vintage sports car",
            "negative_prompt": "blurry",
            "seed": 42,
            "master_image_path": master_rel_path,
            "aspect_ratio": "1:1",
            "resolution_width": 2000,
            "resolution_height": 2000,
            "accumulated_cost_usd": 0.04,
        },
    )
    export_service = ExportService(db_manager=db_manager, storage_service=storage_service)

    zip_bytes = export_service.bundle_export_presets("gen_test123", user_id="local_dev_user")
    assert len(zip_bytes) > 0

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        namelist = zf.namelist()
        assert "01_SocialFeed_1080x1350.png" in namelist
        assert "02_StoryMobile_1080x1920.png" in namelist
        assert "03_WideBanner_1440x780.png" in namelist
        assert "04_Square_1440x1440.png" in namelist
        assert "05_LandscapeDisplay_1730x960.png" in namelist
        assert "manifest.json" in namelist

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["generation_id"] == "gen_test123"
        assert manifest["seed"] == 42


def test_export_service_rejects_unsupported_format(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify unsupported export formats raise a descriptive `ValueError`."""
    img_path = storage_service.upload_bytes("user_1", "generations", "gen_1.png", make_png_bytes(64, 64))
    db_manager.create_generation(
        "user_1",
        {"id": "gen_exp_1", "master_image_path": img_path, "aspect_ratio": "1:1"},
    )
    svc = ExportService(db_manager=db_manager, storage_service=storage_service)
    with pytest.raises(ValueError, match="Unsupported export format"):
        svc.bundle_export_presets("gen_exp_1", export_format="BMP", user_id="user_1")


def test_generation_and_export_flow(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify baseline generation output flows directly into ZIP bundle export."""
    dummy_bytes = make_png_bytes(100, 100, color=(0, 0, 255))
    fake_gemini_client = make_mock_interactions_client(
        png_bytes=dummy_bytes,
        text="prompt text",
        prompt_tokens=100,
        candidate_tokens=100,
        raw_image_bytes=True,
    )
    image_generator = ImageGenerator(client=fake_gemini_client)
    generation_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        client=fake_gemini_client,
        image_generator=image_generator,
    )
    export_service = ExportService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
    )

    res = generation_service.generate_single_baseline(
        moodboard_id="mb_123",
        state_dict={"narrative": "A test scene", "categories": {}},
        positive_prompt="A test photo",
        negative_prompt="",
        seed=12345,
        user_id="user_test",
    )
    assert res["id"].startswith("gen_base_")
    assert res["accumulated_cost_usd"] > 0

    zip_bytes = export_service.bundle_export_presets(
        generation_id=res["id"],
        export_format="PNG",
        user_id="user_test",
    )
    assert len(zip_bytes) > 0
    assert zip_bytes.startswith(b"PK")
