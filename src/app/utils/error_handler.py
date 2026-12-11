"""HTTP exception mapping for backend domain, storage, and Google GenAI API errors."""

from typing import Optional
from fastapi import HTTPException, status
from google.genai import errors as genai_errors

from app.utils.logger import get_logger

logger = get_logger("error_handler")


def _extract_api_status_code(exc: Exception) -> Optional[int]:
    """Extracts an HTTP status code from Google GenAI `APIError` or Interactions `APIStatusError`."""
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        return code if isinstance(code, int) else None
    status_code = getattr(exc, "status_code", None)
    return status_code if isinstance(status_code, int) else None


def _build_bad_request_detail(err_str: str, model_name: str = "") -> str:
    """Returns a sanitized, actionable 400 Bad Request message without leaking internal details."""
    lower_err = (err_str or "").lower()
    target_model = model_name or "configured model"
    extra_note = " Note: Lite image models only support standard 1K resolution." if "lite" in lower_err or "lite" in (model_name or "").lower() else ""

    if any(token in lower_err for token in ("prohibited_content", "safety", "blocked")):
        return "AI rejected the request due to content safety policies. Adjust the prompt or reference media and retry."
    if any(token in lower_err for token in ("unable to process input image", "unable to process", "could not decode")):
        return "AI could not process the uploaded image or PDF. Verify the file is valid and try again."
    if "document" in lower_err and any(token in lower_err for token in ("page", "size", "too large")):
        return "Uploaded PDF exceeds the AI model's document size or page limit."
    if any(token in lower_err for token in ("aspect_ratio", "image_size", "resolution")):
        return f"AI rejected the requested aspect ratio or image resolution for '{target_model}'.{extra_note}"
    if any(token in lower_err for token in ("thinking_level", "response_format")):
        return f"AI rejected an unsupported request configuration for '{target_model}'."
    return f"AI request was rejected as invalid for '{target_model}'.{extra_note}"


def parse_and_raise_http_error(exc: Exception, model_name: str = "", context: str = "") -> None:
    """
    Translates backend and Google GenAI exceptions into sanitized, user-actionable HTTPExceptions.
    Full diagnostic details are logged server-side and never leaked to clients.
    """
    if isinstance(exc, HTTPException):
        raise exc

    err_str = str(exc)
    logger.error(f"Error in {context or 'service'}: {err_str}", exc_info=True)

    # 1. Typed Google GenAI SDK errors first (`APIError.code` and Interactions `APIStatusError.status_code`)
    api_code = _extract_api_status_code(exc)
    if api_code is not None:
        extra_note = " Note: Lite image models only support standard 1K resolution." if "lite" in (model_name or "").lower() else ""
        if api_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"AI model '{model_name or 'configured model'}' was not found or is not enabled.{extra_note}",
            )
        if api_code == 401:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Google AI authentication failed. Check server API credentials.",
            )
        if api_code == 403:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied for AI model '{model_name or 'configured model'}'.",
            )
        if api_code == 429:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Google AI rate limit or quota exceeded. Please retry shortly.",
            )
        if api_code == 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_build_bad_request_detail(err_str, model_name),
            )

    # 2. Typed Python domain/storage/auth errors
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_str)
    if isinstance(exc, FileNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requested resource not found.")
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied for this resource.")

    # 3. Fallback status token matching on wrapped/third-party errors without leaking raw trace strings
    upper_err = err_str.upper()
    if "NOT_FOUND" in upper_err or "404" in err_str:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"AI model '{model_name or 'configured model'}' was not found or is unavailable.",
        )
    if "API_KEY_INVALID" in upper_err or "UNAUTHENTICATED" in upper_err or "401" in err_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google AI authentication failed. Check server API credentials.",
        )
    if "PERMISSION_DENIED" in upper_err or "403" in err_str:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permission denied for AI model '{model_name or 'configured model'}'.",
        )
    if "RESOURCE_EXHAUSTED" in upper_err or "429" in err_str:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Google AI rate limit or quota exceeded. Please retry shortly.",
        )
    if "INVALID_ARGUMENT" in upper_err or "400" in err_str:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_build_bad_request_detail(err_str, model_name),
        )

    prefix = f"{context} failed" if context else "Service error"
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"{prefix}. Check server logs for details.",
    )
