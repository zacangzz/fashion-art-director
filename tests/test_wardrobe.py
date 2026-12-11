import os
import io
import json
import base64
import pytest
from unittest.mock import MagicMock, patch
from PIL import Image
from fastapi.testclient import TestClient

from app.main import app
from app.db.database import FirestoreManager
from app.services.wardrobe_service import WardrobeService
from app.services.generation_service import GenerationService
from app.services.storage_service import StorageService
from app.services.image_generator import ImageGenerator
from fake_firestore import FakeFirestoreClient


@pytest.fixture
def test_db():
    fake_client = FakeFirestoreClient()
    return FirestoreManager(fake_client)


@pytest.fixture
def dummy_image_bytes():
    img = Image.new("RGB", (200, 200), color=(120, 150, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_wardrobe_db_crud(test_db, dummy_image_bytes, tmp_path):
    storage_svc = StorageService(environment="local", storage_dir=str(tmp_path))
    item_rel = storage_svc.upload_bytes("local_dev_user", "wardrobe/crops", "crop1.png", dummy_image_bytes, "image/png")
    source_rel = storage_svc.upload_bytes("local_dev_user", "wardrobe/sources", "source1.png", dummy_image_bytes, "image/png")

    item_data = {
        "id": "wd_test_01",
        "source_image_path": source_rel,
        "label": "Classic Blue Blazer",
        "category": "outerwear",
        "cropped_image_path": item_rel,
        "bbox_json": [0.1, 0.1, 0.6, 0.6],
        "created_at": "2026-08-25T10:00:00Z",
    }
    test_db.create_wardrobe_item(user_id="local_dev_user", item_data=item_data)

    fetched = test_db.get_wardrobe_item("wd_test_01")
    assert fetched is not None
    assert fetched["label"] == "Classic Blue Blazer"
    assert fetched["category"] == "outerwear"
    assert fetched["bbox"] == [0.1, 0.1, 0.6, 0.6]

    items = test_db.list_wardrobe_items(user_id="local_dev_user")
    assert len(items) == 1
    assert items[0]["id"] == "wd_test_01"

    asgn_data = {
        "id": "asgn_01",
        "generation_id": "gen_test_01",
        "wardrobe_item_id": "wd_test_01",
        "pin_number": 1,
        "drop_position": {"x": 0.5, "y": 0.4},
        "target_description": "jacket region",
        "region_bbox": [0.1, 0.2, 0.5, 0.8],
    }
    test_db.create_composition_assignment(user_id="local_dev_user", assignment_data=asgn_data)

    assignments = test_db.list_composition_assignments("gen_test_01")
    assert len(assignments) == 1
    assert assignments[0]["pin_number"] == 1
    assert assignments[0]["wardrobe_label"] == "Classic Blue Blazer"
    assert assignments[0]["drop_position"] == {"x": 0.5, "y": 0.4}

    deleted = test_db.delete_wardrobe_item("wd_test_01")
    assert bool(deleted) is True

    fetched_after = test_db.get_wardrobe_item("wd_test_01")
    assert fetched_after is None
    items_after = test_db.list_wardrobe_items(user_id="local_dev_user")
    assert len(items_after) == 0


def test_segment_and_save_sheet_mocked(test_db, dummy_image_bytes, tmp_path):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = json.dumps({
        "items": [
            {
                "label": "Red Silk Blouse",
                "category": "tops",
                "bounding_box": [10, 10, 80, 80],
            }
        ]
    })
    mock_client.interactions.create.return_value = mock_response

    storage_dir = str(tmp_path / "storage")
    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.download_as_bytes.return_value = dummy_image_bytes
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="local")

    service = WardrobeService(
        db_manager=test_db,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_dir,
        client=mock_client,
    )

    results = service.segment_and_save_sheet(
        image_bytes=dummy_image_bytes,
        original_filename="sheet.png",
        user_id="local_dev_user",
    )

    assert len(results) == 1
    assert results[0]["label"] == "Red Silk Blouse"
    assert results[0]["category"] == "tops"
    assert results[0]["bbox"] is not None


def test_upscale_garment_flow(test_db, dummy_image_bytes, tmp_path):
    storage_dir = str(tmp_path / "storage")
    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.download_as_bytes.return_value = dummy_image_bytes
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="local", storage_dir=storage_dir)

    crop_rel = storage_service.upload_bytes("local_dev_user", "wardrobe/crops", "crop.png", dummy_image_bytes, "image/png")

    test_db.create_wardrobe_item(
        user_id="local_dev_user",
        item_data={
            "id": "item_123",
            "label": "Tweed Jacket",
            "category": "outerwear",
            "cropped_image_path": crop_rel,
            "created_at": "2026-08-25T10:00:00Z",
        }
    )

    fake_client = MagicMock()
    mock_interaction = MagicMock()
    mock_interaction.output_image = MagicMock(data=dummy_image_bytes)
    mock_interaction.usage_metadata = MagicMock(prompt_token_count=100, candidates_token_count=100, total_token_count=200)
    fake_client.interactions.create.return_value = mock_interaction

    image_generator = ImageGenerator(client=fake_client)

    service = WardrobeService(
        db_manager=test_db,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_dir,
        client=fake_client,
        image_generator=image_generator,
    )

    res = service.upscale_garment("item_123", user_id="local_dev_user")
    assert res["id"] == "item_123"
    assert res["upscale_status"] == "completed"

    updated = test_db.get_wardrobe_item("item_123")
    assert updated["upscale_status"] == "completed"
    assert updated["upscaled_image_path"] is not None


def test_wardrobe_api_endpoints(test_db, dummy_image_bytes, tmp_path):
    storage_dir = str(tmp_path / "storage")
    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.download_as_bytes.return_value = dummy_image_bytes
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="local")

    mock_client = MagicMock()
    mock_seg_response = MagicMock()
    mock_seg_response.text = json.dumps({
        "items": [
            {
                "label": "Emerald Silk Shirt",
                "category": "tops",
                "bounding_box": [10, 10, 80, 80],
            }
        ]
    })
    mock_client.interactions.create.return_value = mock_seg_response

    mock_interaction = MagicMock()
    mock_interaction.output_image = MagicMock(data=dummy_image_bytes)
    mock_interaction.text = json.dumps({
        "items": [
            {
                "label": "Emerald Silk Shirt",
                "category": "tops",
                "bounding_box": [10, 10, 80, 80],
            }
        ]
    })
    mock_interaction.output_text = mock_interaction.text
    mock_interaction.usage_metadata = MagicMock(prompt_token_count=100, candidates_token_count=100, total_token_count=200)
    mock_client.interactions.create.return_value = mock_interaction

    image_generator = ImageGenerator(client=mock_client)
    wardrobe_service = WardrobeService(
        db_manager=test_db,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_dir,
        client=mock_client,
        image_generator=image_generator,
    )

    from app.dependencies import get_db_manager, get_storage_service, get_wardrobe_service
    app.dependency_overrides[get_db_manager] = lambda: test_db
    app.dependency_overrides[get_storage_service] = lambda: storage_service
    app.dependency_overrides[get_wardrobe_service] = lambda: wardrobe_service

    client = TestClient(app)

    try:
        # 1. Test GET /api/wardrobe/items when empty
        res = client.get("/api/wardrobe/items")
        assert res.status_code == 200
        assert res.json() == {"items": []}

        # 2. Test POST /api/wardrobe/upload
        upload_res = client.post(
            "/api/wardrobe/upload",
            files={"file": ("test_sheet.png", dummy_image_bytes, "image/png")},
        )
        assert upload_res.status_code == 200
        data = upload_res.json()
        assert len(data["items"]) == 1
        item = data["items"][0]
        assert item["label"] == "Emerald Silk Shirt"
        assert item["category"] == "tops"
        assert item["image_url"].startswith("/api/images/")
        item_id = item["id"]

        # 3. Test GET /api/wardrobe/items with item populated
        list_res = client.get("/api/wardrobe/items")
        assert list_res.status_code == 200
        items = list_res.json()["items"]
        assert len(items) == 1
        assert items[0]["id"] == item_id
        assert items[0]["image_url"].startswith("/api/images/")

        # 4. Test POST /api/wardrobe/items/{item_id}/upscale
        upscale_res = client.post(f"/api/wardrobe/items/{item_id}/upscale", json={})
        assert upscale_res.status_code == 200
        upscale_data = upscale_res.json()
        assert upscale_data["id"] == item_id
        assert upscale_data["upscale_status"] == "completed"
        assert upscale_data["is_upscaled"] is True
        assert upscale_data["upscaled_image_url"].startswith("/api/images/")

        # 5. Test DELETE /api/wardrobe/items/{item_id}
        del_res = client.delete(f"/api/wardrobe/items/{item_id}")
        assert del_res.status_code == 200
        assert del_res.json()["status"] == "deleted"

        # 6. Verify empty list after delete
        list_res_after = client.get("/api/wardrobe/items")
        assert list_res_after.status_code == 200
        assert len(list_res_after.json()["items"]) == 0
    finally:
        app.dependency_overrides.clear()


def test_wardrobe_composition_dual_reference_and_lineage_anchor(test_db, dummy_image_bytes, tmp_path):
    storage_dir = str(tmp_path / "storage")
    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.download_as_bytes.return_value = dummy_image_bytes
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="local", storage_dir=storage_dir)

    # 1. Create root baseline generation in DB (Turn 0)
    root_bytes = dummy_image_bytes
    root_gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_root_001_master.png",
        data=root_bytes,
    )
    test_db.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_root_001",
            "parent_id": None,
            "moodboard_id": None,
            "is_baseline": True,
            "created_at": "2026-09-01T10:00:00Z",
            "schema_json": {},
            "compiled_prompt": "Root baseline scene",
            "negative_prompt": "blurry",
            "seed": 12345,
            "master_image_path": root_gen_path,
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

    # 2. Create Turn 1 wardrobe generation in DB (Parent = gen_root_001)
    turn1_img = Image.new("RGB", (200, 200), color=(180, 120, 100))
    turn1_buf = io.BytesIO()
    turn1_img.save(turn1_buf, format="PNG")
    turn1_bytes = turn1_buf.getvalue()

    turn1_gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_turn1_001_master.png",
        data=turn1_bytes,
    )
    test_db.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_turn1_001",
            "parent_id": "gen_root_001",
            "moodboard_id": None,
            "is_baseline": False,
            "created_at": "2026-09-01T10:05:00Z",
            "schema_json": {"wardrobe_composition": True},
            "compiled_prompt": "Turn 1 shirt composition",
            "negative_prompt": "blurry",
            "seed": 12345,
            "master_image_path": turn1_gen_path,
            "aspect_ratio": "2:3",
            "resolution_width": 2560,
            "resolution_height": 3840,
            "model_name": "gemini-3-pro-image",
            "cost_usd": 0.04,
            "tokens": 1000,
            "accumulated_cost_usd": 0.08,
            "accumulated_tokens": 2000,
        },
    )

    # 3. Create wardrobe item crop in storage
    crop_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="wardrobe",
        filename="crop_trousers.png",
        data=dummy_image_bytes,
    )
    test_db.create_wardrobe_item(
        user_id="local_dev_user",
        item_data={
            "id": "wd_trouser_001",
            "label": "Linen Trousers",
            "category": "bottoms",
            "cropped_image_path": crop_path,
            "created_at": "2026-09-01T10:00:00Z",
        },
    )

    # 4. Mock GenAI interaction client
    mock_client = MagicMock()
    mock_interaction = MagicMock()
    mock_interaction.output_image = MagicMock(data=dummy_image_bytes)
    mock_interaction.usage_metadata = MagicMock(prompt_token_count=150, candidates_token_count=200, total_token_count=350)
    mock_client.interactions.create.return_value = mock_interaction

    image_generator = ImageGenerator(client=mock_client)
    wardrobe_service = WardrobeService(
        db_manager=test_db,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_dir,
        client=mock_client,
        image_generator=image_generator,
    )
    wardrobe_service.ground_wardrobe_pins = MagicMock(return_value={
        "grounded_pins": [{"pin_number": 1, "target_subject": "Subject 1", "body_location": "lower body", "spatial_anchor": "lower center"}],
        "unmodified_subjects_guardrail": "Strictly preserve all other subjects.",
    })

    gen_service = GenerationService(
        db_manager=test_db,
        storage_service=storage_service,
        image_generator=image_generator,
        wardrobe_service=wardrobe_service,
    )

    asgn = {
        "wardrobe_item_id": "wd_trouser_001",
        "pin_number": 1,
        "drop_position": {"x": 0.5, "y": 0.7},
        "target_description": "trouser area",
    }

    # Case A: Turn 1 (Parent = gen_root_001, Lineage Depth = 0 from root)
    res_turn1 = gen_service.compose_wardrobe(
        parent_id="gen_root_001",
        assignments=[asgn],
        user_id="local_dev_user",
    )
    assert res_turn1["generation_id"] is not None
    assert "Master Photographic Canvas Lock" in res_turn1["compiled_prompt"]
    assert "Reference Image #1" in res_turn1["compiled_prompt"]
    assert "PROGRESSIVE STYLING TURN #2" not in res_turn1["compiled_prompt"]

    _, call_turn1_kwargs = mock_client.interactions.create.call_args
    turn1_input = call_turn1_kwargs.get("input", [])
    turn1_images = [item for item in turn1_input if isinstance(item, dict) and item.get("type") == "image"]
    # 1 parent image + 1 garment crop = 2 image references
    assert len(turn1_images) == 2

    # Case B: Turn 2 (Parent = gen_turn1_001, Lineage Depth = 1 from root)
    res_turn2 = gen_service.compose_wardrobe(
        parent_id="gen_turn1_001",
        assignments=[asgn],
        user_id="local_dev_user",
    )
    assert res_turn2["generation_id"] is not None
    compiled_turn2 = res_turn2["compiled_prompt"]
    assert "PROGRESSIVE STYLING TURN #2 CHROMATIC & BASELINE ANCHOR" in compiled_turn2
    assert "locking overall scene color temperature" in compiled_turn2
    assert "Reference Image #2" in compiled_turn2
    assert "Reference Image #1" in compiled_turn2

    # Verify that mock_client.interactions.create was called with root + parent + garment crop for Turn 2
    _, last_call_kwargs = mock_client.interactions.create.call_args
    api_input = last_call_kwargs.get("input", [])
    assert isinstance(api_input, list)
    image_inputs = [item for item in api_input if isinstance(item, dict) and item.get("type") == "image"]
    # 1 root image + 1 parent image + 1 garment crop = 3 image references
    assert len(image_inputs) == 3


def test_ground_wardrobe_pins_vision_and_heuristic(test_db, dummy_image_bytes, tmp_path):
    storage_dir = str(tmp_path / "storage")
    fake_bucket = MagicMock()
    fake_blob = MagicMock()
    fake_blob.download_as_bytes.return_value = dummy_image_bytes
    fake_bucket.blob.return_value = fake_blob
    storage_service = StorageService(bucket=fake_bucket, environment="local", storage_dir=storage_dir)

    # 1. Create a generation in DB
    gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_ground_test_master.png",
        data=dummy_image_bytes,
    )
    test_db.create_generation(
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

    # Mock Vision grounding client
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = json.dumps({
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
    })
    mock_response.usage_metadata = MagicMock(prompt_token_count=120, candidates_token_count=80, total_token_count=200)
    mock_client.interactions.create.return_value = mock_response

    service = WardrobeService(
        db_manager=test_db,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_dir,
        client=mock_client,
    )

    # Test Vision Grounding
    assignments = [
        {
            "pin_number": 1,
            "wardrobe_item_id": "item_top_01",
            "drop_position": {"x": 0.25, "y": 0.40},
            "item_label": "Emerald Silk Shirt",
            "category": "tops",
        }
    ]

    res = service.ground_wardrobe_pins(
        generation_id="gen_ground_001",
        assignments=assignments,
        user_id="local_dev_user",
    )
    assert res["generation_id"] == "gen_ground_001"
    assert len(res["grounded_pins"]) == 1
    pin1 = res["grounded_pins"][0]
    assert pin1["target_subject"] == "Woman on the left with blonde hair"
    assert pin1["body_location"] == "upper garment area"
    assert "mid-left" in pin1["spatial_anchor"]
    assert "Strictly preserve the man on the right" in res["unmodified_subjects_guardrail"]

    # Test Heuristic Fallback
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

