"""Application settings validation and fallback tests.

Reading order:
1. Default field values when optional env vars are unset (`test_config_defaults`).
2. Empty model string fallback behavior (`test_empty_env_model_fallback`).
"""

import pytest

from app.config import Settings


def test_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify default configuration values when runtime env vars are absent."""
    monkeypatch.delenv("GCP_PROJECT_ID", raising=False)
    monkeypatch.delenv("GCS_BUCKET", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    settings = Settings(_env_file=None)
    assert settings.PORT == 7860
    assert settings.HOST == "127.0.0.1"
    assert settings.GCP_PROJECT_ID == "image-gen-studio-local"
    assert settings.GCS_BUCKET == "image-gen-studio-local-bucket"
    assert settings.DAILY_SPEND_CAP_USD == 20.0
    assert settings.ENVIRONMENT == "local"
    assert settings.VISION_MODEL == "gemini-4-hydrogen"
    assert settings.IMAGEN_MODEL == "gemini-nano-banana-3"
    assert not hasattr(settings, "INPAINT_MODEL")


def test_empty_env_model_fallback() -> None:
    """Verify empty model env vars fall back to default model names."""
    settings = Settings(
        VISION_MODEL="",
        IMAGEN_MODEL="",
        _env_file=None,
    )
    assert settings.VISION_MODEL == "gemini-4-hydrogen"
    assert settings.IMAGEN_MODEL == "gemini-nano-banana-3"
