"""VisionService tag extraction, prompt re-sync, conflict check, and spatial analysis tests.

Reading order:
1. Tag Studio extraction, locked-category preservation, fallback, and legacy alias tests.
2. Prompt/lever bidirectional re-sync and conflict detection tests.
3. Interactions API model config, PDF document blocks, and 3D spatial reprojection tests.
"""

import json
from unittest.mock import MagicMock

from app.services.vision_service import VisionService
from fakes import make_mock_interactions_client, make_png_bytes


def test_extract_tag_studio_state_mocked() -> None:
    """Verify `extract_tag_studio_state` parses 9-category tag payloads."""
    extracted_payload = {
        "narrative": "A high-fashion summer editorial in Milan with vibrant colors.",
        "categories": {
            "subject_details": [{"label": "striking female model with copper hair", "weight": 1.0}],
            "objects_props": [{"label": "vintage leather armchair", "weight": 1.0}],
            "wardrobe_hair": [{"label": "silk emerald green slip dress", "weight": 1.0}],
            "environment": [{"label": "sun-drenched Italian courtyard", "weight": 1.0}],
            "layout_framing": [{"label": "medium-close portrait", "weight": 1.0}],
            "lighting": [{"label": "direct golden hour sunlight", "weight": 1.0}],
            "color_profile": [{"label": "warm terracotta and emerald green palette", "weight": 1.0}],
            "camera_optics": [{"label": "shot on 35mm f/1.8 lens", "weight": 1.0}],
            "mood_era": [{"label": "1990s retro luxury vibe", "weight": 1.0}],
        },
    }
    mock_client = make_mock_interactions_client(text=json.dumps(extracted_payload))
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    state = service.extract_tag_studio_state([b"fake_image_bytes"])

    assert state["narrative"] == "A high-fashion summer editorial in Milan with vibrant colors."
    assert "subject_details" in state["categories"]
    assert len(state["categories"]["subject_details"]) == 1
    assert state["categories"]["subject_details"][0]["label"] == "striking female model with copper hair"
    assert state["categories"]["wardrobe_hair"][0]["label"] == "silk emerald green slip dress"


def test_extract_tag_studio_state_preserves_locked_categories() -> None:
    """Verify locked categories keep existing chips instead of being overwritten."""
    extracted_payload = {
        "narrative": "New extracted narrative.",
        "categories": {
            "subject_details": [{"label": "new subject", "weight": 1.0}],
            "camera_optics": [{"label": "50mm f/2.8", "weight": 1.0}],
        },
    }
    mock_client = make_mock_interactions_client(text=json.dumps(extracted_payload))
    existing_categories = {
        "camera_optics": [
            {
                "id": "tag_cam_locked",
                "category": "camera_optics",
                "label": "85mm prime f/1.4",
                "enabled": True,
                "locked": True,
                "isCustom": False,
            }
        ]
    }

    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    state = service.extract_tag_studio_state(
        [b"fake_image_bytes"],
        locked_categories=["camera_optics"],
        existing_categories=existing_categories,
    )

    assert "camera_optics" in state["categories"]
    assert len(state["categories"]["camera_optics"]) == 1
    assert state["categories"]["camera_optics"][0]["label"] == "85mm prime f/1.4"
    assert state["categories"]["camera_optics"][0]["locked"] is True


def test_extract_tag_studio_state_fallback_when_empty() -> None:
    """Verify invalid JSON falls back to default editorial tags rather than failing."""
    mock_client = make_mock_interactions_client(text="invalid json response")
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    state = service.extract_tag_studio_state([b"fake_image_bytes"])

    assert state is not None
    assert "categories" in state
    assert "subject_details" in state["categories"]
    assert len(state["categories"]["subject_details"]) >= 1


def test_extract_scene_schema_backwards_compatibility() -> None:
    """Verify `extract_scene_schema` delegates cleanly to the Tag Studio extractor."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "narrative": "Compatible narrative",
            "categories": {"lighting": [{"label": "soft diffused window light", "weight": 1.0}]},
        })
    )
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    schema = service.extract_scene_schema([b"fake_image_bytes"])

    assert schema["narrative"] == "Compatible narrative"
    assert "lighting" in schema["categories"]


def test_resync_prompt_from_levers() -> None:
    """Verify `resync_prompt_from_levers` returns updated prompt, narrative, and conflicts."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "master_prompt": "Haute couture masterpiece featuring a silk emerald slip dress in an Italian courtyard.",
            "narrative": "Refined Italian courtyard elegance.",
            "conflicts": [
                {
                    "id": "c1",
                    "severity": "info",
                    "conflicting_elements": ["warm tone", "cool dress"],
                    "categories": ["lighting", "wardrobe_hair"],
                    "explanation": "Harmonious contrast.",
                }
            ],
        })
    )
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    result = service.resync_prompt_from_levers(
        narrative="Starting narrative",
        categories={"wardrobe_hair": [{"label": "silk emerald slip dress", "enabled": True}]},
    )

    assert "Haute couture masterpiece" in result["master_prompt"]
    assert result["narrative"] == "Refined Italian courtyard elegance."
    assert len(result["conflicts"]) == 1


def test_resync_levers_from_prompt() -> None:
    """Verify `resync_levers_from_prompt` parses string tags into structured category chips."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "narrative": "Extracted runway narrative.",
            "categories": {
                "subject_details": ["tall avant-garde model"],
                "wardrobe_hair": ["architectural black blazer"],
                "lighting": ["stark high-contrast spotlight"],
            },
            "conflicts": [],
        })
    )
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    result = service.resync_levers_from_prompt(
        master_prompt="A stunning avant-garde runway shot with architectural black blazer under stark spotlight."
    )

    assert result["narrative"] == "Extracted runway narrative."
    assert "wardrobe_hair" in result["categories"]
    assert result["categories"]["wardrobe_hair"][0]["label"] == "architectural black blazer"
    assert result["categories"]["lighting"][0]["label"] == "stark high-contrast spotlight"


def test_check_prompt_conflicts() -> None:
    """Verify `check_prompt_conflicts` returns normalized conflict entries."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "conflicts": [
                {
                    "id": "conflict_1",
                    "severity": "critical",
                    "conflicting_elements": ["pitch dark night", "bright midday sun"],
                    "categories": ["lighting", "environment"],
                    "explanation": "Contradictory environmental lighting conditions specified.",
                    "recommendation": "Choose either daylight or nighttime setting.",
                }
            ]
        })
    )
    service = VisionService(api_key="fake_key", model_name="gemini-3.5-flash-lite", client=mock_client)
    conflicts = service.check_prompt_conflicts(
        master_prompt="A model in pitch dark night with bright midday sun illuminating the background.",
        categories={
            "lighting": [{"label": "bright midday sun"}],
            "environment": [{"label": "pitch dark night"}],
        },
    )

    assert len(conflicts) == 1
    assert conflicts[0]["severity"] == "error"
    assert "Contradictory" in conflicts[0]["explanation"]


def test_vision_service_interactions_uses_low_thinking_and_omits_temperature() -> None:
    """Verify default model uses `thinking_level='low'` and omits `temperature`."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "narrative": "Editorial look",
            "categories": {"lighting": [{"label": "soft daylight", "weight": 1.0}]},
        })
    )
    service = VisionService(api_key="fake_key", client=mock_client)
    assert service.model_name == "gemini-4-hydrogen"

    service.extract_tag_studio_state([b"fake_image_bytes"])
    assert mock_client.interactions.create.called
    call_kwargs = mock_client.interactions.create.call_args.kwargs
    assert call_kwargs["model"] == "gemini-4-hydrogen"
    assert call_kwargs["generation_config"] == {"thinking_level": "low"}
    assert "temperature" not in call_kwargs["generation_config"]


def test_vision_service_extract_tag_studio_state_sends_pdf_as_document_block() -> None:
    """Verify PDF moodboards emit `document` blocks alongside the user prompt."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "narrative": "1990s editorial moodboard from PDF.",
            "categories": {"mood_era": [{"label": "1990s nostalgia"}]},
        })
    )
    service = VisionService(api_key="fake_key", client=mock_client)
    pdf_bytes = b"%PDF-1.5 fake moodboard pdf"
    state = service.extract_tag_studio_state([pdf_bytes], prompt="1990s summer editorial")

    assert state["narrative"] == "1990s editorial moodboard from PDF."
    sent_input = mock_client.interactions.create.call_args.kwargs["input"]
    assert any(
        item.get("type") == "document" and item.get("mime_type") == "application/pdf"
        for item in sent_input
    )
    assert any(
        item.get("type") == "text" and "1990s summer editorial" in item.get("text", "")
        for item in sent_input
    )


def test_vision_service_analyze_spatial_scene() -> None:
    """Verify 3D spatial reprojection returns directives, token usage, and USD cost."""
    mock_client = make_mock_interactions_client(
        text="""
        {
          "camera_and_perspective_directive": "Frame with wide 28mm lens at eye level facing directly towards the large window.",
          "subject_spatial_placement_directive": "Position the two brothers standing naturally in the midground in front of the window glass.",
          "photometric_lighting_and_shadow_directive": "Natural golden sunlight streaming through the window creating soft rim lighting on hair and authentic contact floor shadows.",
          "unified_scene_synthesis_prompt": "Editorial fashion photograph of the two brothers standing in front of the floor-to-ceiling glass window."
        }
        """,
        prompt_tokens=850,
        candidate_tokens=180,
    )
    vision_service = VisionService(
        api_key="fake-key",
        client=mock_client,
        model_name="gemini-3.7-flash",
    )

    subj_bytes = make_png_bytes()
    bg_bytes = make_png_bytes()
    staging_params = {
        "subject_x": 0.5,
        "subject_y": 0.65,
        "camera_x": 0.5,
        "camera_y": 0.9,
        "camera_angle": "facing_window",
        "focal_length_mm": 28,
        "zoom_level": "wide",
    }

    result = vision_service.analyze_spatial_scene_reprojection(
        subject_image_bytes=subj_bytes,
        background_image_bytes=bg_bytes,
        user_prompt="with the boys as primary focus, camera facing the window, zoom out slightly",
        staging_params=staging_params,
    )

    assert "wide 28mm" in result["camera_and_perspective_directive"]
    assert "two brothers" in result["subject_spatial_placement_directive"]
    assert "golden sunlight" in result["photometric_lighting_and_shadow_directive"]
    assert result["tokens"]["total_token_count"] == 1030
    assert result["cost_usd"] > 0.0
