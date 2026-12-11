"""Regression tests for Phase 2 backend integrity, concurrency, and utility fixes."""

import base64
import io
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException
from google.genai import _interactions_errors as interactions_errors
from PIL import Image

from app.db.database import FirestoreManager
from app.services.export_service import ExportService
from app.services.image_generator import (
    ImageGenerator,
    resolve_model_image_size,
)
from app.services.prompt_compiler import PromptCompiler
from app.services.storage_service import StorageService
from app.utils import currency_service
from app.utils.error_handler import parse_and_raise_http_error
from app.utils.interactions_client import _is_retryable_error
from app.utils.pricing import DEFAULT_FALLBACK_PRICING, get_model_pricing_for_date
from fake_firestore import FakeFirestoreClient


def _sample_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_pricing_empty_model_returns_default_fallback():
    pricing = get_model_pricing_for_date("", db=None)
    assert pricing == DEFAULT_FALLBACK_PRICING


def test_currency_service_fallback_source_and_chronological_cache():
    currency_service._RATE_CACHE.clear()
    with patch("app.utils.currency_service.fetch_live_usd_sgd_rate", return_value=None):
        fake_db = FakeFirestoreClient()
        record = currency_service.sync_daily_exchange_rate(db=fake_db)
        assert record["source"] == "fallback"

    with currency_service._CACHE_LOCK:
        currency_service._RATE_CACHE["2026-01-01"] = 1.31
        currency_service._RATE_CACHE["2026-12-01"] = 1.39
        currency_service._RATE_CACHE["2026-06-01"] = 1.34

    with patch("app.utils.currency_service.fetch_live_usd_sgd_rate", return_value=None):
        rate = currency_service.get_daily_exchange_rate("2026-12-02", db=None)
        assert rate == pytest.approx(1.39)


def test_error_handler_passthrough_and_typed_sanitization():
    existing = HTTPException(status_code=418, detail="Teapot")
    with pytest.raises(HTTPException) as exc_info:
        parse_and_raise_http_error(existing, context="Test")
    assert exc_info.value.status_code == 418

    with pytest.raises(HTTPException) as not_found_exc:
        parse_and_raise_http_error(FileNotFoundError("/secret/path/.env"), context="Lookup")
    assert not_found_exc.value.status_code == 404
    assert ".env" not in not_found_exc.value.detail

    with pytest.raises(HTTPException) as perm_exc:
        parse_and_raise_http_error(PermissionError("forbidden secret"), context="Auth")
    assert perm_exc.value.status_code == 403

    with pytest.raises(HTTPException) as val_exc:
        parse_and_raise_http_error(ValueError("bad value"), context="Validate")
    assert val_exc.value.status_code == 400


def _make_interactions_error(cls, status_code: int, message: str):
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1/interactions")
    response = httpx.Response(status_code, request=request)
    return cls(message, response=response, body={"error": {"message": message}})


def test_error_handler_maps_interactions_status_errors_and_sanitizes_400():
    bad_img_err = _make_interactions_error(
        interactions_errors.BadRequestError,
        400,
        "Error code: 400 - {'error': {'message': 'Unable to process input image. Please retry or report in https://developers.generativeai.google/guide/troubleshooting'}}",
    )
    with pytest.raises(HTTPException) as exc_info:
        parse_and_raise_http_error(bad_img_err, model_name="gemini-4-hydrogen", context="Vision")
    assert exc_info.value.status_code == 400
    assert "uploaded image or PDF" in exc_info.value.detail
    assert "https://" not in exc_info.value.detail

    safety_err = _make_interactions_error(
        interactions_errors.BadRequestError,
        400,
        "Error code: 400 - {'error': {'message': 'Request rejected due to prohibited_content'}}",
    )
    with pytest.raises(HTTPException) as safety_exc:
        parse_and_raise_http_error(safety_err, model_name="gemini-nano-banana-3", context="Gen")
    assert safety_exc.value.status_code == 400
    assert "content safety policies" in safety_exc.value.detail

    aspect_err = _make_interactions_error(
        interactions_errors.BadRequestError,
        400,
        "Error code: 400 - Invalid aspect_ratio supplied",
    )
    with pytest.raises(HTTPException) as aspect_exc:
        parse_and_raise_http_error(aspect_err, model_name="gemini-nano-banana-3", context="Gen")
    assert aspect_exc.value.status_code == 400
    assert "aspect ratio or image resolution" in aspect_exc.value.detail

    rate_err = _make_interactions_error(interactions_errors.RateLimitError, 429, "Quota exceeded")
    with pytest.raises(HTTPException) as rate_exc:
        parse_and_raise_http_error(rate_err, model_name="gemini-4-hydrogen", context="Vision")
    assert rate_exc.value.status_code == 429

    not_found_err = _make_interactions_error(interactions_errors.NotFoundError, 404, "Model missing")
    with pytest.raises(HTTPException) as nf_exc:
        parse_and_raise_http_error(not_found_err, model_name="gemini-4-hydrogen", context="Vision")
    assert nf_exc.value.status_code == 404
    assert "gemini-4-hydrogen" in nf_exc.value.detail


def test_interactions_client_is_retryable_checks_status_code():
    err_500 = _make_interactions_error(interactions_errors.InternalServerError, 500, "Internal error")
    err_503 = _make_interactions_error(interactions_errors.InternalServerError, 503, "Backend busy")
    err_400 = _make_interactions_error(interactions_errors.BadRequestError, 400, "Bad request")

    assert _is_retryable_error(err_500) is True
    assert _is_retryable_error(err_503) is True
    assert _is_retryable_error(err_400) is False


def test_image_generator_size_resolution_base64_and_thread_local_metrics():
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

    png_b64 = base64.b64encode(_sample_png()).decode("utf-8")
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


def test_compile_delta_prompt_preserves_custom_tags():
    compiled = PromptCompiler.compile_delta_prompt(
        narrative="Same editorial portrait",
        categories={"subject_details": ["tailored wool coat"]},
        baseline_narrative="Same editorial portrait",
        baseline_categories={"subject_details": ["tailored wool coat"]},
        custom_tags=["anamorphic lens flare", "velvet collar"],
    )
    assert "anamorphic lens flare" in compiled
    assert "velvet collar" in compiled


def test_export_service_rejects_unsupported_format(tmp_path):
    db_mgr = FirestoreManager(FakeFirestoreClient())
    storage = StorageService(environment="local", storage_dir=str(tmp_path / "storage"))
    img_path = storage.upload_bytes("user_1", "generations", "gen_1.png", _sample_png())
    db_mgr.create_generation(
        "user_1",
        {"id": "gen_exp_1", "master_image_path": img_path, "aspect_ratio": "1:1"},
    )
    svc = ExportService(db_manager=db_mgr, storage_service=storage)
    with pytest.raises(ValueError, match="Unsupported export format"):
        svc.bundle_export_presets("gen_exp_1", export_format="BMP", user_id="user_1")
