import io
import os
import base64
import pytest
from PIL import Image
from unittest.mock import MagicMock, patch

from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.utils.image_utils import (
    normalize_interaction_aspect_ratio,
    prepare_interaction_input,
    to_interaction_image_input,
)
from google.genai import types
from app.db.database import FirestoreManager
from fake_firestore import FakeFirestoreClient


def test_normalize_interaction_aspect_ratio():
    assert normalize_interaction_aspect_ratio("1.8:1") == "16:9"
    assert normalize_interaction_aspect_ratio("1.85:1") == "16:9"
    assert normalize_interaction_aspect_ratio("2.39:1") == "21:9"
    assert normalize_interaction_aspect_ratio("1:1") == "1:1"
    assert normalize_interaction_aspect_ratio("2:3") == "2:3"
    assert normalize_interaction_aspect_ratio("16:9") == "16:9"
    assert normalize_interaction_aspect_ratio("unknown_ratio") == "16:9"


def test_to_interaction_image_input():
    img = Image.new("RGB", (800, 600), color=(100, 150, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    result = to_interaction_image_input(raw_bytes, optimize=False)
    assert result["type"] == "image"
    assert result["mime_type"] == "image/png"
    assert len(base64.b64decode(result["data"])) == len(raw_bytes)


def test_save_generation_image(tmp_path):
    storage_dir = str(tmp_path / "storage")
    fake_db = FakeFirestoreClient()
    db_mgr = FirestoreManager(fake_db)
    service = GenerationService(db_manager=db_mgr, api_key="fake", storage_dir=storage_dir)

    img_4k = Image.new("RGB", (3840, 2160), color=(255, 0, 0))
    buf = io.BytesIO()
    img_4k.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    storage_path, w, h = service._save_generation_image("local_dev_user", "out_master.png", raw_bytes, "16:9")
    assert (w, h) == (3840, 2160)
    assert os.path.exists(service.storage_service.get_local_file_path(storage_path))


def test_image_generator_generate(tmp_path):
    img_4k = Image.new("RGB", (100, 100), color=(255, 0, 0))
    buf = io.BytesIO()
    img_4k.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    mock_client = MagicMock()
    mock_interaction = MagicMock()
    mock_interaction.output_image = MagicMock(data=raw_bytes)
    mock_interaction.usage_metadata = MagicMock(prompt_token_count=100, candidates_token_count=100, total_token_count=200)
    mock_client.interactions.create.return_value = mock_interaction

    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    output = generator.generate(
        prompt="A photo",
        aspect_ratio="16:9",
        image_size="4K",
    )
    assert len(output) > 0
    assert mock_client.interactions.create.called


def test_image_generator_timeout_fails_fast():
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = Exception("Request timed out. This is a client-side timeout.")

    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    with pytest.raises(Exception) as exc_info:
        generator.generate(prompt="Test timeout", aspect_ratio="1:1")
    assert "Request timed out" in str(exc_info.value)
    # Must only call once (fail fast without retrying)
    assert mock_client.interactions.create.call_count == 1


def test_image_generator_transient_retry():
    img_1k = Image.new("RGB", (100, 100), color=(0, 255, 0))
    buf = io.BytesIO()
    img_1k.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    mock_client = MagicMock()
    mock_success = MagicMock()
    mock_success.output_image = MagicMock(data=raw_bytes)
    mock_success.usage_metadata = MagicMock(prompt_token_count=50, candidates_token_count=50, total_token_count=100)

    # First attempt raises 503, second succeeds
    mock_client.interactions.create.side_effect = [
        Exception("503 Service Unavailable"),
        mock_success,
    ]

    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    output = generator.generate(prompt="Test retry", aspect_ratio="1:1")
    assert len(output) > 0
    assert mock_client.interactions.create.call_count == 2


def test_image_generator_nano_banana_3_defaults_and_params():
    from app.services.image_generator import resolve_model_image_size

    img = Image.new("RGB", (100, 100), color=(0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    mock_client = MagicMock()
    mock_interaction = MagicMock()
    mock_interaction.output_image = MagicMock(data=raw_bytes)
    mock_interaction.usage_metadata = MagicMock(prompt_token_count=100, candidates_token_count=0, total_token_count=100)
    mock_client.interactions.create.return_value = mock_interaction

    generator = ImageGenerator(client=mock_client)
    assert generator.default_model == "gemini-nano-banana-3"
    assert resolve_model_image_size("gemini-nano-banana-3", "512px") == "1K"
    assert resolve_model_image_size("gemini-nano-banana-3", "0.5K") == "1K"
    assert resolve_model_image_size("gemini-nano-banana-3", "4K") == "4K"
    assert resolve_model_image_size("gemini-nano-banana-3", "8K") == "8K"

    generator.generate(
        prompt="A couture gown",
        aspect_ratio="2:3",
        temperature=1.0,
        image_size="4K",
    )
    call_kwargs = mock_client.interactions.create.call_args.kwargs
    assert call_kwargs["model"] == "gemini-nano-banana-3"
    assert "generation_config" not in call_kwargs


def test_pdf_inputs_emit_document_blocks_without_mutating_caller():
    pdf_bytes = b"%PDF-1.5 fake moodboard document"
    expected_b64 = base64.b64encode(pdf_bytes).decode("utf-8")

    for optimize_flag in (True, False):
        block = to_interaction_image_input(pdf_bytes, optimize=optimize_flag)
        assert block == {
            "type": "document",
            "data": expected_b64,
            "mime_type": "application/pdf",
        }

    legacy_dict = {
        "type": "image",
        "mime_type": "application/pdf",
        "data": expected_b64,
    }
    bare_dict = {
        "data": expected_b64,
        "mime_type": "application/pdf",
    }
    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")

    prepared = prepare_interaction_input([
        pdf_bytes,
        bare_dict,
        legacy_dict,
        pdf_part,
        "Extract visual tags",
    ])
    assert isinstance(prepared, list)
    assert len(prepared) == 5
    for idx in range(4):
        assert prepared[idx]["type"] == "document"
        assert prepared[idx]["mime_type"] == "application/pdf"
        assert prepared[idx]["data"] == expected_b64
    assert prepared[4] == {"type": "text", "text": "Extract visual tags"}
    assert legacy_dict["type"] == "image"  # Caller dict must not be mutated


def test_png_input_still_emits_image_block():
    img = Image.new("RGB", (64, 64), color=(12, 34, 56))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    prepared = prepare_interaction_input([raw_bytes, "Describe"])
    assert prepared[0]["type"] == "image"
    assert prepared[0]["mime_type"] == "image/png"

