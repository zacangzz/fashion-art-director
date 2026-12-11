"""Error sanitization and Interactions API retry classification tests.

Reading order:
1. Helper constructing synthetic `google.genai` Interactions HTTP errors.
2. HTTP error passthrough, sanitization, and retryability tests.
"""

import httpx
import pytest
from fastapi import HTTPException
from google.genai import _interactions_errors as interactions_errors

from app.utils.error_handler import parse_and_raise_http_error
from app.utils.interactions_client import _is_retryable_error


def _make_interactions_error(cls: type[Exception], status_code: int, message: str) -> Exception:
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1/interactions")
    response = httpx.Response(status_code, request=request)
    return cls(message, response=response, body={"error": {"message": message}})


def test_error_handler_passthrough_and_typed_sanitization() -> None:
    """Verify existing HTTPExceptions pass through and local paths are scrubbed."""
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


def test_error_handler_maps_interactions_status_errors_and_sanitizes_400() -> None:
    """Verify Interactions API errors map to expected status codes with sanitized details."""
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


def test_interactions_client_is_retryable_checks_status_code() -> None:
    """Verify 5xx Interactions errors are retryable and 400 errors are not."""
    err_500 = _make_interactions_error(interactions_errors.InternalServerError, 500, "Internal error")
    err_503 = _make_interactions_error(interactions_errors.InternalServerError, 503, "Backend busy")
    err_400 = _make_interactions_error(interactions_errors.BadRequestError, 400, "Bad request")

    assert _is_retryable_error(err_500) is True
    assert _is_retryable_error(err_503) is True
    assert _is_retryable_error(err_400) is False
