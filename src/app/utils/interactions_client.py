"""Shared Google GenAI Interactions API client helpers for text and multimodal JSON tasks."""

import random
import time
from typing import Any, Dict, Optional, Tuple

from google.genai import errors as genai_errors

from app.utils.logger import get_logger
from app.utils.pricing import extract_usage_metadata

logger = get_logger("interactions_client")

_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if code in _TRANSIENT_STATUS_CODES:
            return True
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and status_code in _TRANSIENT_STATUS_CODES:
        return True
    err_str = str(exc)
    return any(
        token in err_str
        for token in ("429", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "DEADLINE_EXCEEDED")
    )


def _normalize_schema(response_schema: Any) -> Optional[Dict[str, Any]]:
    if response_schema is None:
        return None
    if isinstance(response_schema, dict):
        return response_schema
    if hasattr(response_schema, "model_json_schema"):
        try:
            return response_schema.model_json_schema()
        except Exception:
            return None
    return None


def extract_interaction_text(interaction: Any) -> str:
    """Extracts text from a GenAI Interactions API response or test stub."""
    output_text = getattr(interaction, "output_text", None)
    if isinstance(output_text, str) and output_text:
        return output_text

    steps = getattr(interaction, "steps", None)
    if steps:
        for step in reversed(steps):
            step_type = getattr(step, "type", None) or (step.get("type") if isinstance(step, dict) else None)
            if step_type != "model_output":
                continue
            content = getattr(step, "content", None) or (step.get("content", []) if isinstance(step, dict) else [])
            for chunk in content:
                chunk_text = chunk.get("text") if isinstance(chunk, dict) else getattr(chunk, "text", None)
                if isinstance(chunk_text, str) and chunk_text:
                    return chunk_text

    legacy_text = getattr(interaction, "text", None)
    if isinstance(legacy_text, str):
        return legacy_text
    return ""


def create_text_interaction(
    client: Any,
    *,
    model: str,
    input_payload: Any,
    system_instruction: Optional[str] = None,
    response_mime_type: Optional[str] = None,
    response_schema: Optional[Any] = None,
    thinking_level: Optional[str] = "low",
    max_retries: int = 3,
) -> Tuple[str, Dict[str, Any]]:
    """
    Executes a Google GenAI `client.interactions.create` call with transient backoff
    and returns `(output_text, usage_metadata)`.
    """
    if not hasattr(client, "interactions") or not hasattr(client.interactions, "create"):
        raise RuntimeError("GenAI Client is missing required `interactions.create` interface.")

    kwargs: Dict[str, Any] = {
        "model": model,
        "input": input_payload,
    }
    if system_instruction:
        kwargs["system_instruction"] = system_instruction

    schema_dict = _normalize_schema(response_schema)
    if response_mime_type == "application/json" or schema_dict is not None:
        resp_fmt: Dict[str, Any] = {
            "type": "text",
            "mime_type": response_mime_type or "application/json",
        }
        if schema_dict is not None:
            resp_fmt["schema"] = schema_dict
        kwargs["response_format"] = resp_fmt

    if thinking_level:
        kwargs["generation_config"] = {"thinking_level": thinking_level}

    last_exc: Optional[Exception] = None
    attempts = max(1, max_retries)
    for attempt in range(attempts):
        try:
            interaction = client.interactions.create(**kwargs)
            return extract_interaction_text(interaction), extract_usage_metadata(interaction)
        except Exception as exc:
            last_exc = exc
            if attempt + 1 >= attempts or not _is_retryable_error(exc):
                raise
            backoff = min(8.0, (1.5 * (2**attempt)) + random.uniform(0.0, 0.5))
            logger.warning(
                f"Transient Interactions API error for '{model}' (attempt {attempt + 1}/{attempts}): {exc}. "
                f"Retrying in {backoff:.2f}s..."
            )
            time.sleep(backoff)

    if last_exc:
        raise last_exc
    raise RuntimeError("Interactions call failed without an exception.")
