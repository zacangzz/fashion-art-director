"""Pricing calculation, usage metadata extraction, and currency rate cache tests.

Reading order:
1. Token usage metadata parsing (`test_extract_usage_metadata_*`).
2. Model pricing calculation and ceiling rounding (`test_calculate_cost_*`, `test_round_up_cost_ceiling_rule`, `test_pricing_empty_model_returns_default_fallback`).
3. Daily exchange rate fallback and chronological cache ordering (`test_currency_service_fallback_source_and_chronological_cache`).
"""

from unittest.mock import MagicMock, patch

import pytest

from app.utils import currency_service
from app.utils.pricing import (
    DEFAULT_FALLBACK_PRICING,
    calculate_cost,
    extract_usage_metadata,
    get_model_pricing_for_date,
    round_up_cost,
)
from fakes import FakeFirestoreClient


def test_extract_usage_metadata_from_object() -> None:
    """Verify usage extraction from standard object attributes."""
    class DummyUsage:
        prompt_token_count = 120
        candidates_token_count = 45
        total_token_count = 165

    class DummyResponse:
        usage_metadata = DummyUsage()

    usage = extract_usage_metadata(DummyResponse())
    assert usage["prompt_token_count"] == 120
    assert usage["candidates_token_count"] == 45
    assert usage["total_token_count"] == 165


def test_extract_usage_metadata_from_dict() -> None:
    """Verify usage extraction from dictionary payloads."""
    resp_dict = {
        "usage_metadata": {
            "prompt_token_count": 200,
            "candidates_token_count": 80,
            "total_token_count": 280,
        }
    }
    usage = extract_usage_metadata(resp_dict)
    assert usage["prompt_token_count"] == 200
    assert usage["candidates_token_count"] == 80
    assert usage["total_token_count"] == 280


def test_extract_usage_metadata_interactions_and_mock_safety() -> None:
    """Verify Interactions API usage shapes and safe handling of unset MagicMocks."""
    class InteractionsUsageObj:
        total_input_tokens = 300
        total_output_tokens = 120
        total_thought_tokens = 80
        total_tokens = 500

    class InteractionsRespObj:
        usage = InteractionsUsageObj()

    parsed_obj = extract_usage_metadata(InteractionsRespObj())
    assert parsed_obj == {
        "prompt_token_count": 300,
        "candidates_token_count": 200,
        "total_token_count": 500,
    }

    parsed_dict = extract_usage_metadata({
        "usage": {
            "total_input_tokens": 150,
            "total_output_tokens": 50,
            "total_thought_tokens": 25,
        }
    })
    assert parsed_dict == {
        "prompt_token_count": 150,
        "candidates_token_count": 75,
        "total_token_count": 225,
    }

    mock_resp = MagicMock()
    assert extract_usage_metadata(mock_resp) == {
        "prompt_token_count": 0,
        "candidates_token_count": 0,
        "total_token_count": 0,
    }


def test_calculate_cost_text_model() -> None:
    """Verify token-based USD and SGD cost computation for text models."""
    cost_info = calculate_cost(
        model="gemini-3.7-flash",
        prompt_tokens=1000,
        candidates_tokens=1000,
    )
    assert cost_info["breakdown"]["prompt_cost_usd"] == 0.001
    assert cost_info["breakdown"]["candidates_cost_usd"] == 0.004
    assert cost_info["cost_usd"] == 0.005
    assert cost_info["cost_sgd"] > 0
    assert cost_info["exchange_rate"] > 0
    assert cost_info["total_tokens"] == 2000


def test_calculate_cost_image_model() -> None:
    """Verify per-image cost computation for 4K image models."""
    cost_info_4k = calculate_cost(
        model="gemini-3-pro-image",
        prompt_tokens=100,
        candidates_tokens=0,
        images_count=1,
        image_size="4K",
    )
    assert cost_info_4k["breakdown"]["images_cost_usd"] == 0.24
    assert cost_info_4k["cost_usd"] >= 0.24
    assert cost_info_4k["cost_sgd"] >= cost_info_4k["cost_usd"]
    assert cost_info_4k["exchange_rate"] > 1.0


def test_calculate_cost_hydrogen_and_nano_banana_3() -> None:
    """Verify pricing tiers for `gemini-4-hydrogen` and `gemini-nano-banana-3`."""
    hydrogen_cost = calculate_cost(
        model="gemini-4-hydrogen",
        prompt_tokens=1_000_000,
        candidates_tokens=1_000_000,
    )
    assert hydrogen_cost["breakdown"]["prompt_cost_usd"] == 1.5
    assert hydrogen_cost["breakdown"]["candidates_cost_usd"] == 7.5
    assert hydrogen_cost["cost_usd"] == 9.0

    for size, expected_img_cost in [
        ("1K", 0.034),
        ("2K", 0.051),
        ("4K", 0.114),
        ("8K", 0.341),
    ]:
        nb3_cost = calculate_cost(
            model="gemini-nano-banana-3",
            prompt_tokens=0,
            candidates_tokens=0,
            images_count=1,
            image_size=size,
        )
        assert nb3_cost["breakdown"]["images_cost_usd"] == expected_img_cost


def test_round_up_cost_ceiling_rule() -> None:
    """Verify micro-cent costs round strictly up to 3 decimal places."""
    assert round_up_cost(0.0001, 3) == 0.001
    assert round_up_cost(0.0401, 3) == 0.041
    assert round_up_cost(0.0400, 3) == 0.040
    assert round_up_cost(0.0, 3) == 0.0


def test_pricing_empty_model_returns_default_fallback() -> None:
    """Verify empty model names return default fallback pricing."""
    pricing = get_model_pricing_for_date("", db=None)
    assert pricing == DEFAULT_FALLBACK_PRICING


def test_currency_service_fallback_source_and_chronological_cache(
    monkeypatch: pytest.MonkeyPatch,
    fake_firestore: FakeFirestoreClient,
) -> None:
    """Verify currency fallback source and chronological cache lookup without leaking state."""
    monkeypatch.setattr(currency_service, "_RATE_CACHE", {})
    with patch("app.utils.currency_service.fetch_live_usd_sgd_rate", return_value=None):
        record = currency_service.sync_daily_exchange_rate(db=fake_firestore)
        assert record["source"] == "fallback"

    with currency_service._CACHE_LOCK:
        currency_service._RATE_CACHE["2026-01-01"] = 1.31
        currency_service._RATE_CACHE["2026-12-01"] = 1.39
        currency_service._RATE_CACHE["2026-06-01"] = 1.34

    with patch("app.utils.currency_service.fetch_live_usd_sgd_rate", return_value=None):
        rate = currency_service.get_daily_exchange_rate("2026-12-02", db=None)
        assert rate == pytest.approx(1.39)
