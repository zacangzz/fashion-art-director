"""GenerationService orchestration tests for fine-tuning, refinement, inpainting, and composition.

Reading order:
1. Fine-tuning, inpainting, and progressive refinement lineage tests.
2. Image persistence and direct photo ingestion tests.
3. Spatial staging, wardrobe composition, and prop composition tests.
"""

import io
import os
from unittest.mock import MagicMock

from PIL import Image

from app.db.database import FirestoreManager
from app.schemas.domain import TagCategory, TagChip
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerationResult, ImageGenerator
from app.services.prop_service import PropService
from app.services.storage_service import StorageService
from app.services.wardrobe_service import WardrobeService
from fakes import make_mock_interactions_client, make_png_bytes


def test_fine_tune_generation_mocked(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify seed-locked fine-tuning reads parent reference image and persists child record."""
    parent_bytes = make_png_bytes()
    parent_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_base_01_master.png",
        data=parent_bytes,
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_base_01",
            "parent_id": None,
            "moodboard_id": "mb_test_123",
            "is_baseline": True,
            "schema_json": {"narrative": "parent goal"},
            "compiled_prompt": "parent prompt",
            "negative_prompt": "blurry",
            "seed": 918231,
            "master_image_path": parent_path,
            "aspect_ratio": "2:3",
            "resolution_width": 1080,
            "resolution_height": 1620,
        },
    )

    mock_client = make_mock_interactions_client(png_bytes=parent_bytes)
    image_generator = ImageGenerator(client=mock_client)
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake_key",
        client=mock_client,
        image_generator=image_generator,
    )
    state = {
        "narrative": "Fine-tuned goal with altered lighting.",
        "categories": {
            "lighting": [{"label": "dramatic rim light", "weight": 1.0, "enabled": True}],
        },
    }
    res = service.fine_tune_generation(
        parent_id="gen_base_01",
        state=state,
        seed=918231,
        use_image_reference=True,
        user_id="local_dev_user",
    )

    assert res["generation_id"].startswith("gen_")
    assert res["parent_id"] == "gen_base_01"
    assert res["seed"] == 918231
    assert "Fine-tuned goal with altered lighting." in res["compiled_prompt"]
    assert "dramatic rim light" in res["compiled_prompt"]

    assert mock_client.interactions.create.called
    sent_input = mock_client.interactions.create.call_args.kwargs["input"]
    assert any(isinstance(item, dict) and item.get("type") == "image" for item in sent_input)

    child_rec = db_manager.get_generation(res["generation_id"])
    assert child_rec is not None
    assert child_rec["parent_id"] == "gen_base_01"


def test_fine_tune_generation_with_tag_chip_instances(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify fine-tuning accepts Pydantic `TagChip` instances directly."""
    parent_bytes = make_png_bytes()
    parent_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_base_02_master.png",
        data=parent_bytes,
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_base_02",
            "parent_id": None,
            "moodboard_id": "mb_test_456",
            "is_baseline": True,
            "schema_json": {"narrative": "parent"},
            "compiled_prompt": "parent prompt",
            "negative_prompt": "blurry",
            "seed": 123456,
            "master_image_path": parent_path,
            "aspect_ratio": "2:3",
            "resolution_width": 1080,
            "resolution_height": 1620,
        },
    )

    mock_client = make_mock_interactions_client(png_bytes=parent_bytes)
    image_generator = ImageGenerator(client=mock_client)
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake_key",
        client=mock_client,
        image_generator=image_generator,
    )
    chip = TagChip(
        id="tag_1",
        category=TagCategory.SUBJECT_DETAILS,
        label="copper hair model",
        enabled=True,
        locked=False,
    )

    res = service.fine_tune_generation(
        parent_id="gen_base_02",
        narrative="Refined scene with Pydantic chips",
        categories={"subject_details": [chip]},
        seed=123456,
        use_image_reference=False,
        user_id="local_dev_user",
    )

    assert res["generation_id"].startswith("gen_")
    assert "copper hair model" in res["compiled_prompt"]
    assert db_manager.get_generation(res["generation_id"]) is not None


def test_inpaint_region_audit_and_mask_tracking(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify regional inpainting computes mask coverage stats and stores generation record."""
    dummy_png = make_png_bytes(width=200, height=200)
    mock_client = make_mock_interactions_client(png_bytes=dummy_png)
    image_generator = ImageGenerator(client=mock_client)
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake_key",
        client=mock_client,
        image_generator=image_generator,
    )

    mask_img = Image.new("RGB", (200, 200), color="black")
    for y in range(50, 100):
        for x in range(50, 100):
            mask_img.putpixel((x, y), (255, 255, 255))
    mb = io.BytesIO()
    mask_img.save(mb, format="PNG")

    res = service.inpaint_region(
        parent_id="",
        image_bytes=dummy_png,
        mask_bytes=mb.getvalue(),
        prompt="Change handbag to a red clutch",
        seed=777888,
        aspect_ratio="1:1",
        user_id="local_dev_user",
    )

    assert res["generation_id"].startswith("gen_")
    assert res["seed"] == 777888
    assert res["mask_stats"]["coverage_percentage"] == 6.25
    assert db_manager.get_generation(res["generation_id"]) is not None


def test_refinement_generation_lineage_and_color_anchor(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify multi-turn refinement anchors Turn 2+ to the root baseline image."""
    root_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_root_refine_master.png",
        data=sample_png_bytes,
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_root_refine",
            "parent_id": None,
            "moodboard_id": None,
            "is_baseline": True,
            "created_at": "2026-09-01T10:00:00Z",
            "schema_json": {},
            "compiled_prompt": "Root scene before refinement",
            "negative_prompt": "blurry",
            "seed": 112233,
            "master_image_path": root_path,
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

    turn1_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_turn1_refine_master.png",
        data=sample_png_bytes,
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_turn1_refine",
            "parent_id": "gen_root_refine",
            "moodboard_id": None,
            "is_baseline": False,
            "created_at": "2026-09-01T10:05:00Z",
            "schema_json": {"refinement_prompt": "Make background softer"},
            "compiled_prompt": "Turn 1 refinement",
            "negative_prompt": "blurry",
            "seed": 112233,
            "master_image_path": turn1_path,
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

    mock_client = make_mock_interactions_client(png_bytes=sample_png_bytes)
    image_generator = ImageGenerator(client=mock_client)
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        client=mock_client,
        image_generator=image_generator,
    )

    res_t1 = service.refine_generation(
        parent_id="gen_root_refine",
        prompt="Add sunglasses to subject",
        seed=112233,
        user_id="local_dev_user",
    )
    assert res_t1["generation_id"] is not None
    assert "{USER_PROMPT}" not in res_t1["compiled_prompt"]
    assert "Add sunglasses to subject" in res_t1["compiled_prompt"]
    assert "Color Constancy Lock" in res_t1["compiled_prompt"]
    assert "PROGRESSIVE REFINEMENT TURN #2" not in res_t1["compiled_prompt"]

    res_t2 = service.refine_generation(
        parent_id="gen_turn1_refine",
        prompt="Adjust lighting to subtle rim light",
        seed=112233,
        user_id="local_dev_user",
    )
    assert res_t2["generation_id"] is not None
    assert "{USER_PROMPT}" not in res_t2["compiled_prompt"]
    assert "Adjust lighting to subtle rim light" in res_t2["compiled_prompt"]
    assert "Reference Image #1 is the PRISTINE ROOT SCENE" in res_t2["compiled_prompt"]
    assert "Reference Image #2 is the CURRENT SCENE" in res_t2["compiled_prompt"]

    _, last_call_kwargs = mock_client.interactions.create.call_args
    api_input = last_call_kwargs.get("input", [])
    assert isinstance(api_input, list)
    image_inputs = [item for item in api_input if isinstance(item, dict) and item.get("type") == "image"]
    assert len(image_inputs) == 2


def test_save_generation_image(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `_save_generation_image` writes 4K PNGs and returns exact pixel dimensions."""
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake",
    )
    raw_bytes = make_png_bytes(width=3840, height=2160, color=(255, 0, 0))
    storage_path, w, h = service._save_generation_image(
        "local_dev_user",
        "out_master.png",
        raw_bytes,
        "16:9",
    )
    assert (w, h) == (3840, 2160)
    assert os.path.exists(service.storage_service.get_local_file_path(storage_path))


def test_save_generation_image_embeds_srgb_profile(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `_save_generation_image` embeds an sRGB ICC profile on untagged outputs."""
    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
    )
    raw_bytes = make_png_bytes(width=80, height=120, color=(100, 150, 200))

    master_path, w, h = service._save_generation_image("user_123", "gen_test_01.png", raw_bytes, "2:3")
    assert (w, h) == (80, 120)

    saved_bytes = storage_service.download_bytes(master_path)
    saved_img = Image.open(io.BytesIO(saved_bytes))
    assert "icc_profile" in saved_img.info
    assert len(saved_img.info["icc_profile"]) > 0


def test_register_uploaded_photo_conforms_and_extracts_prose(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify direct photo upload conforms canvas, sanitizes prose, and saves generation doc."""
    wardrobe_service = MagicMock()
    wardrobe_service.generate_photo_scene_description.return_value = "Worm's-eye shot of kids on grass."

    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        wardrobe_service=wardrobe_service,
    )

    raw_bytes = make_png_bytes(1651, 1838)
    result = service.register_uploaded_photo(raw_bytes, filename="FT3.png", user_id="test_user")

    assert result["aspect_ratio"] == "4:5"
    assert result["compiled_prompt"] == "Worm's-eye shot of models on grass."
    assert result["resolution"] == {"width": 1651, "height": 2064}

    gen_doc = db_manager.get_generation(result["generation_id"])
    assert gen_doc is not None
    assert gen_doc["compiled_prompt"] == "Worm's-eye shot of models on grass."
    assert gen_doc["aspect_ratio"] == "4:5"
    assert gen_doc["schema_json"]["has_scene_prose"] is True


def test_generation_service_spatial_staging_two_pass(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify two-pass spatial refinement runs Vision reprojection before dual-ref generation."""
    storage_service.upload_bytes("test_user", "generations", "parent.png", sample_png_bytes)
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_parent_spatial",
            "user_id": "test_user",
            "master_image_path": "test_user/generations/parent.png",
            "seed": 123456,
            "accumulated_cost_usd": 0.05,
            "accumulated_tokens": 1000,
        },
    )
    storage_service.upload_bytes("test_user", "backgrounds", "bg_window.png", sample_png_bytes)
    db_manager.create_background_reference(
        user_id="test_user",
        bg_data={
            "id": "bg_window_ref",
            "original_filename": "window.png",
            "image_path": "test_user/backgrounds/bg_window.png",
        },
    )

    mock_vision = MagicMock()
    mock_vision.analyze_spatial_scene_reprojection.return_value = {
        "camera_and_perspective_directive": "Camera 24mm wide angle facing the glass window.",
        "subject_spatial_placement_directive": "Brothers in front of window.",
        "photometric_lighting_and_shadow_directive": "Window ambient backlighting.",
        "unified_scene_synthesis_prompt": "Brothers at window scene.",
        "cost_usd": 0.0035,
        "tokens": {"total_token_count": 500},
    }

    mock_img_gen = MagicMock()
    mock_img_gen.generate_with_metrics.return_value = ImageGenerationResult(
        image_bytes=sample_png_bytes,
        metrics={
            "cost_usd": 0.151,
            "total_token_count": 1200,
            "cost_breakdown": {"prompt_cost_usd": 0.001, "images_cost_usd": 0.15},
        },
    )

    gen_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        vision_service=mock_vision,
        image_generator=mock_img_gen,
    )

    result = gen_service.refine_generation(
        parent_id="gen_parent_spatial",
        prompt="boys facing the window, zoom out",
        seed=123456,
        background_reference_id="bg_window_ref",
        spatial_staging={
            "subject_x": 0.5,
            "subject_y": 0.65,
            "camera_angle": "facing_window",
            "focal_length_mm": 24,
            "zoom_level": "wide",
        },
        user_id="test_user",
    )

    mock_vision.analyze_spatial_scene_reprojection.assert_called_once()
    mock_img_gen.generate_with_metrics.assert_called_once()
    passed_refs = mock_img_gen.generate_with_metrics.call_args.kwargs.get("reference_images") or []
    assert len(passed_refs) == 2

    import pytest
    assert result["cost_usd"] == pytest.approx(0.151 + 0.0035, rel=1e-3)
    assert result["tokens"] == 1200 + 500
    assert result["background_harmonization_meta"]["spatial_staging"]["focal_length_mm"] == 24


def test_compose_wardrobe_legacy_upload_on_the_fly_fallback_and_locks(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify legacy uploads trigger on-the-fly scene prose extraction and safety scrubbing."""
    parent_path = storage_service.upload_bytes(
        user_id="test_user",
        category="generations",
        filename="gen_upload_legacy_master.png",
        data=make_png_bytes(1651, 2064),
    )
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_upload_legacy",
            "master_image_path": parent_path,
            "compiled_prompt": "Directly ingested photo: Ft3",
            "prompt": "Directly ingested photo: Ft3",
            "model_name": "direct_upload",
            "aspect_ratio": "4:5",
            "seed": 12345,
        },
    )

    crop_path = storage_service.upload_bytes(
        user_id="test_user",
        category="wardrobe",
        filename="crop_kenzo.png",
        data=make_png_bytes(200, 200),
    )
    db_manager.create_wardrobe_item(
        user_id="test_user",
        item_data={
            "id": "item_kenzo",
            "label": "Kenzo Tiger T-Shirt",
            "category": "tops",
            "cropped_image_path": crop_path,
            "extracted_details": {
                "has_text_or_logo": True,
                "exact_text_content": ["KENZO PARIS"],
                "has_graphic_or_print": True,
                "graphic_description": "Embroidered tiger graphic",
            },
        },
    )

    wardrobe_service = MagicMock()
    wardrobe_service.generate_photo_scene_description.return_value = (
        "Master scene: extreme worm's-eye view of children on grass with daisies."
    )
    wardrobe_service.ground_wardrobe_pins.return_value = {
        "grounded_pins": [
            {
                "pin_number": 1,
                "target_subject": "boy in yellow shorts",
                "body_location": "upper torso",
                "spatial_anchor": "left side of frame",
            }
        ],
        "unmodified_subjects_guardrail": "Keep girl on right strictly unchanged.",
    }

    image_generator = MagicMock()
    image_generator.generate_with_metrics.return_value = ImageGenerationResult(
        image_bytes=make_png_bytes(1651, 2064),
        metrics={"cost_usd": 0.04, "total_token_count": 500},
    )

    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
        wardrobe_service=wardrobe_service,
    )
    service.compose_wardrobe(
        parent_id="gen_upload_legacy",
        assignments=[{"pin_number": 1, "wardrobe_item_id": "item_kenzo"}],
        user_id="test_user",
    )

    wardrobe_service.generate_photo_scene_description.assert_called_once()
    updated_parent = db_manager.get_generation("gen_upload_legacy")
    assert "Master scene: extreme worm's-eye view" in updated_parent["compiled_prompt"]

    call_args = image_generator.generate_with_metrics.call_args.kwargs
    prompt_text = call_args["prompt"]
    assert "ORIGINAL BASE SCENE REFERENCE" not in prompt_text
    assert "Master scene: extreme worm's-eye view" not in prompt_text
    assert "Master Photographic Canvas Lock" in prompt_text
    assert "35mm" not in prompt_text
    assert "(shown in Reference Image #2)" in prompt_text

    assert "boy" not in prompt_text.lower()
    assert "girl" not in prompt_text.lower()
    assert "children" not in prompt_text.lower()
    assert "upper torso" not in prompt_text.lower()
    assert "model in yellow shorts" in prompt_text
    assert "upper garment area" in prompt_text
    assert "Keep model on right strictly unchanged" in prompt_text
    assert len(call_args["reference_images"]) == 2


def test_compose_wardrobe_ai_baseline_retains_scene_anchor(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify AI baseline wardrobe composition uses Master Photographic Canvas Lock."""
    parent_path = storage_service.upload_bytes(
        user_id="test_user",
        category="generations",
        filename="gen_base_test_master.png",
        data=make_png_bytes(1024, 1536),
    )
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_base_test",
            "master_image_path": parent_path,
            "compiled_prompt": "A nostalgic 1990s raw photo of two models laughing on a sunlit patio.",
            "prompt": "A nostalgic 1990s raw photo of two models laughing on a sunlit patio.",
            "model_name": "gemini-3-pro-image",
            "aspect_ratio": "2:3",
            "seed": 756782,
        },
    )

    crop_path = storage_service.upload_bytes(
        user_id="test_user",
        category="wardrobe",
        filename="crop_tee.png",
        data=make_png_bytes(200, 200),
    )
    db_manager.create_wardrobe_item(
        user_id="test_user",
        item_data={
            "id": "item_tee",
            "label": "Vintage Tee",
            "category": "tops",
            "cropped_image_path": crop_path,
        },
    )

    image_generator = MagicMock()
    image_generator.generate_with_metrics.return_value = ImageGenerationResult(
        image_bytes=make_png_bytes(1024, 1536),
        metrics={"cost_usd": 0.04, "total_token_count": 500},
    )

    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
    )
    service.compose_wardrobe(
        parent_id="gen_base_test",
        assignments=[{"pin_number": 1, "wardrobe_item_id": "item_tee"}],
        user_id="test_user",
    )

    prompt_text = image_generator.generate_with_metrics.call_args.kwargs["prompt"]
    assert "ORIGINAL BASE SCENE REFERENCE" not in prompt_text
    assert "A nostalgic 1990s raw photo of two models laughing on a sunlit patio." not in prompt_text
    assert "Master Photographic Canvas Lock" in prompt_text
    assert "35mm" not in prompt_text


def test_compose_wardrobe_multi_turn_upload_lineage_suppresses_scene_anchor(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify Turn 2 upload lineage keeps canvas invariance lock and injects progressive anchor."""
    root_path = storage_service.upload_bytes(
        user_id="test_user",
        category="generations",
        filename="gen_upload_root_master.png",
        data=make_png_bytes(1651, 2064),
    )
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_upload_root",
            "master_image_path": root_path,
            "compiled_prompt": "Reverse-engineered narrative scene description of the upload.",
            "model_name": "direct_upload",
            "aspect_ratio": "4:5",
            "seed": 12345,
            "schema_json": {"task": "direct_photo_upload"},
        },
    )

    turn1_path = storage_service.upload_bytes(
        user_id="test_user",
        category="generations",
        filename="gen_wardrobe_turn1_master.png",
        data=make_png_bytes(1651, 2064),
    )
    db_manager.create_generation(
        user_id="test_user",
        gen_data={
            "id": "gen_wardrobe_turn1",
            "parent_id": "gen_upload_root",
            "master_image_path": turn1_path,
            "compiled_prompt": "Prompt from turn 1",
            "model_name": "gemini-3-pro-image",
            "aspect_ratio": "4:5",
            "seed": 12345,
        },
    )

    crop_path = storage_service.upload_bytes(
        user_id="test_user",
        category="wardrobe",
        filename="crop_jeans.png",
        data=make_png_bytes(200, 200),
    )
    db_manager.create_wardrobe_item(
        user_id="test_user",
        item_data={
            "id": "item_jeans",
            "label": "Vintage Jeans",
            "category": "bottoms",
            "cropped_image_path": crop_path,
        },
    )

    image_generator = MagicMock()
    image_generator.generate_with_metrics.return_value = ImageGenerationResult(
        image_bytes=make_png_bytes(1651, 2064),
        metrics={"cost_usd": 0.04, "total_token_count": 500},
    )

    service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
    )
    service.compose_wardrobe(
        parent_id="gen_wardrobe_turn1",
        assignments=[{"pin_number": 1, "wardrobe_item_id": "item_jeans"}],
        user_id="test_user",
    )

    prompt_text = image_generator.generate_with_metrics.call_args.kwargs["prompt"]
    assert "ORIGINAL BASE SCENE REFERENCE" not in prompt_text
    assert "Master Photographic Canvas Lock" in prompt_text
    assert "PROGRESSIVE STYLING TURN #2 CHROMATIC & BASELINE ANCHOR" in prompt_text
    assert "35mm" not in prompt_text


def test_wardrobe_composition_dual_reference_and_lineage_anchor(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify Turn 1 sends [parent, garment] and Turn 2 sends [root, parent, garment]."""
    root_gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_root_001_master.png",
        data=sample_png_bytes,
    )
    db_manager.create_generation(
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

    turn1_gen_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_turn1_001_master.png",
        data=make_png_bytes(200, 200, color=(180, 120, 100)),
    )
    db_manager.create_generation(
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

    crop_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="wardrobe",
        filename="crop_trousers.png",
        data=sample_png_bytes,
    )
    db_manager.create_wardrobe_item(
        user_id="local_dev_user",
        item_data={
            "id": "wd_trouser_001",
            "label": "Linen Trousers",
            "category": "bottoms",
            "cropped_image_path": crop_path,
            "created_at": "2026-09-01T10:00:00Z",
        },
    )

    mock_client = make_mock_interactions_client(
        png_bytes=sample_png_bytes,
        prompt_tokens=150,
        candidate_tokens=200,
        raw_image_bytes=True,
    )
    image_generator = ImageGenerator(client=mock_client)
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_service.storage_dir,
        client=mock_client,
        image_generator=image_generator,
    )
    wardrobe_service.ground_wardrobe_pins = MagicMock(
        return_value={
            "grounded_pins": [
                {
                    "pin_number": 1,
                    "target_subject": "Subject 1",
                    "body_location": "lower body",
                    "spatial_anchor": "lower center",
                }
            ],
            "unmodified_subjects_guardrail": "Strictly preserve all other subjects.",
        }
    )

    gen_service = GenerationService(
        db_manager=db_manager,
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

    res_turn1 = gen_service.compose_wardrobe(
        parent_id="gen_root_001",
        assignments=[asgn],
        user_id="local_dev_user",
    )
    assert res_turn1["generation_id"] is not None
    assert "Master Photographic Canvas Lock" in res_turn1["compiled_prompt"]
    assert "Reference Image #1" in res_turn1["compiled_prompt"]
    assert "PROGRESSIVE STYLING TURN #2" not in res_turn1["compiled_prompt"]

    turn1_input = mock_client.interactions.create.call_args.kwargs.get("input", [])
    turn1_images = [item for item in turn1_input if isinstance(item, dict) and item.get("type") == "image"]
    assert len(turn1_images) == 2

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

    turn2_input = mock_client.interactions.create.call_args.kwargs.get("input", [])
    turn2_images = [item for item in turn2_input if isinstance(item, dict) and item.get("type") == "image"]
    assert len(turn2_images) == 3


def test_prop_composition_service(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify prop composition sends Turn 1 [parent, prop] and Turn 2 [root, parent, prop]."""
    root_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="root.png",
        data=sample_png_bytes,
    )
    turn1_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="turn1.png",
        data=make_png_bytes(200, 200, color=(110, 140, 190)),
    )
    prop_crop_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="props/items",
        filename="vase_crop.png",
        data=sample_png_bytes,
    )

    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_prop_root",
            "user_id": "local_dev_user",
            "master_image_path": root_path,
            "seed": 100001,
            "aspect_ratio": "1:1",
            "is_baseline": True,
            "parent_id": None,
        },
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_prop_turn1",
            "user_id": "local_dev_user",
            "master_image_path": turn1_path,
            "seed": 100001,
            "aspect_ratio": "1:1",
            "is_baseline": False,
            "parent_id": "gen_prop_root",
        },
    )
    db_manager.create_prop_item(
        user_id="local_dev_user",
        item_data={
            "id": "prop_vase_01",
            "label": "Nordic Ceramic Vase",
            "category": "decor",
            "cropped_image_path": prop_crop_path,
            "scale_preset": "medium",
        },
    )

    mock_client = make_mock_interactions_client(
        png_bytes=sample_png_bytes,
        prompt_tokens=150,
        candidate_tokens=200,
        raw_image_bytes=True,
    )
    image_generator = ImageGenerator(
        client=mock_client,
        default_model="gemini-3.1-flash-image",
    )
    prop_service = PropService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="dummy_key",
        vision_model="gemini-3.7-flash",
        imagen_model="gemini-3.1-flash-image",
        client=mock_client,
        image_generator=image_generator,
    )
    prop_service.ground_prop_boxes = MagicMock(
        return_value={
            "grounded_props": [
                {
                    "pin_number": 1,
                    "label": "Nordic Ceramic Vase",
                    "category": "decor",
                    "host_surface": "wooden coffee table",
                    "scale_context": "medium tabletop scale (approx 25-30cm height)",
                    "contact_shadows": "soft ambient occlusion shadow on tabletop surface",
                    "depth_placement": "midground, resting stably on table plane",
                }
            ],
            "scene_guardrails": "Strictly preserve model identity, clothing, and background architecture.",
        }
    )

    gen_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
        prop_service=prop_service,
    )
    asgn = {
        "prop_item_id": "prop_vase_01",
        "pin_number": 1,
        "bounding_box": {"ymin": 0.4, "xmin": 0.4, "ymax": 0.6, "xmax": 0.6},
        "scale_preset": "medium",
        "scale_factor": 0.3,
        "item_label": "Nordic Ceramic Vase",
        "notes": "rest on wooden table with soft contact shadows",
    }

    res_turn1 = gen_service.compose_props(
        parent_id="gen_prop_root",
        assignments=[asgn],
        user_id="local_dev_user",
    )
    assert res_turn1["generation_id"] is not None
    assert "Nordic Ceramic Vase" in res_turn1["compiled_prompt"]
    assert "wooden coffee table" in res_turn1["compiled_prompt"]
    assert "Strictly preserve model identity" in res_turn1["compiled_prompt"]
    assert "Reference Image #1" in res_turn1["compiled_prompt"]
    assert "PROGRESSIVE PROP PLACEMENT TURN #2" not in res_turn1["compiled_prompt"]

    turn1_input = mock_client.interactions.create.call_args.kwargs.get("input", [])
    turn1_images = [item for item in turn1_input if isinstance(item, dict) and item.get("type") == "image"]
    assert len(turn1_images) == 2

    res_turn2 = gen_service.compose_props(
        parent_id="gen_prop_turn1",
        assignments=[asgn],
        user_id="local_dev_user",
    )
    assert res_turn2["generation_id"] is not None
    assert "PROGRESSIVE SCENE TURN #2 CHROMATIC & BASELINE ANCHOR" in res_turn2["compiled_prompt"]
    assert "locking overall scene color temperature" in res_turn2["compiled_prompt"]
    assert "Reference Image #2" in res_turn2["compiled_prompt"]
    assert "Reference Image #1" in res_turn2["compiled_prompt"]

    turn2_input = mock_client.interactions.create.call_args.kwargs.get("input", [])
    turn2_images = [item for item in turn2_input if isinstance(item, dict) and item.get("type") == "image"]
    assert len(turn2_images) == 3

    assignments_in_db = db_manager.list_prop_assignments(res_turn2["generation_id"])
    assert len(assignments_in_db) == 1
    assert assignments_in_db[0]["pin_number"] == 1
