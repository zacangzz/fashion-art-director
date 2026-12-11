"""HTTP exception mapping for backend domain, storage, and Google GenAI API errors."""

from fastapi import HTTPException, status
from google.genai import errors as genai_errors

from app.utils.logger import get_logger

logger = get_logger("error_handler")


def parse_and_raise_http_error(exc: Exception, model_name: str = "", context: str = "") -> None:
    """
    Translates backend and Google GenAI exceptions into sanitized, user-actionable HTTPExceptions.
    Full diagnostic details are logged server-side and never leaked to clients.
    """
    if isinstance(exc, HTTPException):
        raise exc

    err_str = str(exc)
    logger.error(f"Error in {context or 'service'}: {err_str}", exc_info=True)

    # 1. Typed Google GenAI SDK errors first
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        extra_note = " Note: Lite image models only support standard 1K resolution." if "lite" in (model_name or "").lower() else ""
        if code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"AI model '{model_name or 'configured model'}' was not found or is not enabled.{extra_note}",
            )
        if code == 401:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Google AI authentication failed. Check server API credentials.",
            )
        if code == 403:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied for AI model '{model_name or 'configured model'}'.",
            )
        if code == 429:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Google AI rate limit or quota exceeded. Please retry shortly.",
            )
        if code == 400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"AI request was rejected as invalid{extra_note}",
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
            detail="AI request was rejected due to invalid input.",
        )

    prefix = f"{context} failed" if context else "Service error"
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"{prefix}. Check server logs for details.",
    )
