"""WardrobeService segmentation, upscaling, spatial pin grounding, and photo prose tests.

Reading order:
1. Sheet segmentation (`test_segment_and_save_sheet_mocked`).
2. Garment 4K upscaling (`test_upscale_garment_flow`).
3. Vision & heuristic spatial pin grounding (`test_ground_wardrobe_pins_vision_and_heuristic`).
4. Direct photo scene prose extraction (`test_wardrobe_service_generate_photo_scene_description`).
"""

import json
from unittest.mock import MagicMock

from app.db.database import FirestoreManager
from app.services.image_generator import ImageGenerator
from app.services.storage_service import StorageService
from app.services.wardrobe_service import WardrobeService
from fakes import make_mock_interactions_client


def test_segment_and_save_sheet_mocked(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify lookbook sheet segmentation crops garments and stores DB records."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "items": [
                {
                    "label": "Red Silk Blouse",
                    "category": "tops",
                    "bounding_box": [10, 10, 80, 80],
                }
            ]
        })
    )
    service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_service.storage_dir,
        client=mock_client,
    )

    results = service.segment_and_save_sheet(
        image_bytes=sample_png_bytes,
        original_filename="sheet.png",
        user_id="local_dev_user",
    )

    assert len(results) == 1
    assert results[0]["label"] == "Red Silk Blouse"
    assert results[0]["category"] == "tops"
    assert results[0]["bbox"] is not None


def test_upscale_garment_flow(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify garment upscaling updates DB status and persists upscaled image path."""
    crop_rel = storage_service.upload_bytes(
        "local_dev_user",
        "wardrobe/crops",
        "crop.png",
        sample_png_bytes,
        "image/png",
    )
    db_manager.create_wardrobe_item(
        user_id="local_dev_user",
        item_data={
            "id": "item_123",
            "label": "Tweed Jacket",
            "category": "outerwear",
            "cropped_image_path": crop_rel,
            "created_at": "2026-08-25T10:00:00Z",
        },
    )

    fake_client = make_mock_interactions_client(
        png_bytes=sample_png_bytes,
        prompt_tokens=100,
        candidate_tokens=100,
        raw_image_bytes=True,
    )
    image_generator = ImageGenerator(client=fake_client)
    service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_service.storage_dir,
        client=fake_client,
        image_generator=image_generator,
    )

    res = service.upscale_garment("item_123", user_id="local_dev_user")
    assert res["id"] == "item_123"
    assert res["upscale_status"] == "completed"

    updated = db_manager.get_wardrobe_item("item_123")
    assert updated["upscale_status"] == "completed"
    assert updated["upscaled_image_path"] is not None


def test_ground_wardrobe_pins_vision_and_heuristic(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify Vision-based pin grounding and heuristic quadrant fallback."""
    gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_ground_test_master.png",
        data=sample_png_bytes,
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_ground_001",
            "parent_id": None,
            "moodboard_id": None,
            "is_baseline": True,
            "created_at": "2026-09-01T10:00:00Z",
            "schema_json": {},
            "compiled_prompt": "Test ground scene",
            "negative_prompt": "blurry",
            "seed": 12345,
            "master_image_path": gen_path,
            "aspect_ratio": "2:3",
            "resolution_width": 2560,
            "resolution_height": 3840,
            "model_name": "gemini-3-pro-image",
            "cost_usd": 0.04,
            "tokens": 1000,
            "accumulated_cost_usd": 0.04,
            "accumulated_tokens": 1000,
        },
    )

    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "grounded_pins": [
                {
                    "pin_number": 1,
                    "target_subject": "Woman on the left with blonde hair",
                    "body_location": "upper torso / chest",
                    "spatial_anchor": "mid-left quadrant (x: 25%, y: 40%)",
                    "current_attire": "white linen blouse",
                }
            ],
            "unmodified_subjects_guardrail": "Strictly preserve the man on the right with dark hair.",
        }),
        prompt_tokens=120,
        candidate_tokens=80,
    )
    service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_service.storage_dir,
        client=mock_client,
    )

    res = service.ground_wardrobe_pins(
        generation_id="gen_ground_001",
        assignments=[
            {
                "pin_number": 1,
                "wardrobe_item_id": "item_top_01",
                "drop_position": {"x": 0.25, "y": 0.40},
                "item_label": "Emerald Silk Shirt",
                "category": "tops",
            }
        ],
        user_id="local_dev_user",
    )
    assert res["generation_id"] == "gen_ground_001"
    assert len(res["grounded_pins"]) == 1
    pin1 = res["grounded_pins"][0]
    assert pin1["target_subject"] == "Woman on the left with blonde hair"
    assert pin1["body_location"] == "upper garment area"
    assert "mid-left" in pin1["spatial_anchor"]
    assert "Strictly preserve the man on the right" in res["unmodified_subjects_guardrail"]

    heuristic_res = service._heuristic_spatial_grounding([
        {
            "pin_number": 2,
            "drop_position": {"x": 0.8, "y": 0.8},
            "item_label": "Leather Boots",
            "category": "footwear",
        }
    ])
    assert len(heuristic_res["grounded_pins"]) == 1
    h_pin = heuristic_res["grounded_pins"][0]
    assert "right side" in h_pin["target_subject"]
    assert "lower garment area" in h_pin["body_location"]
    assert "lower-right quadrant" in h_pin["spatial_anchor"]


def test_wardrobe_service_generate_photo_scene_description(db_manager: FirestoreManager) -> None:
    """Verify direct photo ingestion invokes the vision model with scene-prose instructions."""
    mock_client = make_mock_interactions_client(
        text="A candid, atmospheric worm's-eye view of two young siblings on a lush meadow.",
        prompt_tokens=150,
        candidate_tokens=80,
    )
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        api_key="mock_key",
        storage_service=MagicMock(),
        client=mock_client,
    )

    desc = wardrobe_service.generate_photo_scene_description(
        b"\x89PNGfake",
        vision_model="gemini-3.5-flash-lite",
    )
    assert "worm's-eye view of two young siblings" in desc
    mock_client.interactions.create.assert_called_once()
    call_kwargs = mock_client.interactions.create.call_args.kwargs
    assert call_kwargs["model"] == "gemini-3.5-flash-lite"
    assert any("Scene Context & Atmosphere" in str(item) for item in call_kwargs["input"])
