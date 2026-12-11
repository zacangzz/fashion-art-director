"""ImageGenerator Interactions API, retry, resolution, and metric isolation tests.

Reading order:
1. Core generation, timeout fail-fast, and 503 transient retry tests.
2. Nano Banana 3 parameter handling and reference image interleaving tests.
3. Size resolution, base64 validation, and thread-local metric isolation tests.
"""

import base64
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.image_generator import ImageGenerator, resolve_model_image_size
from fakes import make_mock_interactions_client, make_png_bytes


def test_image_generator_generate() -> None:
    """Verify `ImageGenerator.generate` invokes Interactions API and returns PNG bytes."""
    raw_bytes = make_png_bytes(100, 100, color=(255, 0, 0))
    mock_client = make_mock_interactions_client(
        png_bytes=raw_bytes,
        prompt_tokens=100,
        candidate_tokens=100,
        raw_image_bytes=True,
    )
    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    output = generator.generate(
        prompt="A photo",
        aspect_ratio="16:9",
        image_size="4K",
    )
    assert len(output) > 0
    assert mock_client.interactions.create.called


def test_image_generator_timeout_fails_fast() -> None:
    """Verify client-side timeout exceptions are not retried."""
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = Exception("Request timed out. This is a client-side timeout.")

    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    with pytest.raises(Exception) as exc_info:
        generator.generate(prompt="Test timeout", aspect_ratio="1:1")
    assert "Request timed out" in str(exc_info.value)
    assert mock_client.interactions.create.call_count == 1


def test_image_generator_transient_retry() -> None:
    """Verify transient 503 errors trigger a retry and succeed on the next attempt."""
    raw_bytes = make_png_bytes(100, 100, color=(0, 255, 0))
    mock_success = make_mock_interactions_client(
        png_bytes=raw_bytes,
        prompt_tokens=50,
        candidate_tokens=50,
        raw_image_bytes=True,
    ).interactions.create.return_value

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        Exception("503 Service Unavailable"),
        mock_success,
    ]

    generator = ImageGenerator(client=mock_client, default_model="gemini-3-pro-image")
    output = generator.generate(prompt="Test retry", aspect_ratio="1:1")
    assert len(output) > 0
    assert mock_client.interactions.create.call_count == 2


def test_image_generator_nano_banana_3_defaults_and_params() -> None:
    """Verify `gemini-nano-banana-3` defaults, image size clamping, and omitted generation_config."""
    raw_bytes = make_png_bytes(100, 100, color=(0, 0, 255))
    mock_client = make_mock_interactions_client(
        png_bytes=raw_bytes,
        prompt_tokens=100,
        candidate_tokens=0,
        raw_image_bytes=True,
    )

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


def test_image_generator_size_resolution_base64_and_thread_local_metrics() -> None:
    """Verify model size clamping, invalid base64 rejection, suffix opt-out, and thread-local metrics."""
    assert resolve_model_image_size("gemini-nano-banana-3", "8k") == "8K"
    assert resolve_model_image_size("gemini-nano-banana-2.1", "8k") == "4K"
    assert resolve_model_image_size("gemini-3.1-flash-lite-image", "4k") == "1K"

    mock_client = MagicMock()
    bad_interaction = SimpleNamespace(
        output_image=SimpleNamespace(data="!!!not-valid-base64!!!"),
        usage=SimpleNamespace(prompt_token_count=10, candidates_token_count=0, total_token_count=10),
    )
    mock_client.interactions.create.return_value = bad_interaction
    generator = ImageGenerator(client=mock_client, default_model="gemini-nano-banana-3")
    with pytest.raises(ValueError, match="Invalid base64"):
        generator.generate_with_metrics(prompt="Test prompt")

    png_b64 = base64.b64encode(make_png_bytes(64, 64, color=(10, 20, 30))).decode("utf-8")
    good_interaction = SimpleNamespace(
        output_image=SimpleNamespace(data=png_b64),
        usage=SimpleNamespace(prompt_token_count=20, candidates_token_count=5, total_token_count=25),
    )
    mock_client.interactions.create.return_value = good_interaction

    res_no_suffix = generator.generate_with_metrics(
        prompt="Exact inpaint prompt",
        append_suffix=False,
    )
    assert res_no_suffix.image_bytes.startswith(b"\x89PNG")
    sent_input = mock_client.interactions.create.call_args.kwargs["input"]
    assert sent_input == "Exact inpaint prompt"

    results = {}

    def _worker(tag: str, model: str) -> None:
        r = generator.generate_with_metrics(prompt=f"prompt {tag}", model=model)
        results[tag] = (r.metrics, dict(generator.last_call_metrics))

    t1 = threading.Thread(target=_worker, args=("lite", "gemini-3.1-flash-lite-image"))
    t2 = threading.Thread(target=_worker, args=("nb3", "gemini-nano-banana-3"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results["lite"][0] == results["lite"][1]
    assert results["nb3"][0] == results["nb3"][1]
    assert results["lite"][0]["image_size"] == "1K"
    assert results["nb3"][0]["image_size"] == "4K"


def test_image_generator_reference_image_interleaving() -> None:
    """Verify multi-image calls label reference images while single-image calls omit redundant tags."""
    mock_client = make_mock_interactions_client(
        png_bytes=make_png_bytes(),
        text="generated",
        prompt_tokens=100,
        candidate_tokens=100,
    )
    gen = ImageGenerator(client=mock_client)

    img1 = make_png_bytes(50, 50)
    img2 = make_png_bytes(60, 60)

    gen.generate(
        prompt="Compose scene",
        reference_images=[img1, img2],
        model="gemini-3.1-flash-image",
    )
    call_items = mock_client.interactions.create.call_args.kwargs["input"]
    text_labels = [item["text"] for item in call_items if isinstance(item, dict) and item.get("type") == "text"]
    assert "Reference Image #1:" in text_labels
    assert "Reference Image #2:" in text_labels

    mock_client.interactions.create.reset_mock()
    gen.generate(
        prompt="Single image edit",
        reference_images=[img1],
        model="gemini-3.1-flash-image",
    )
    single_call_items = mock_client.interactions.create.call_args.kwargs["input"]
    single_text_labels = [
        item["text"] for item in single_call_items if isinstance(item, dict) and item.get("type") == "text"
    ]
    assert "Reference Image #1:" not in single_text_labels
