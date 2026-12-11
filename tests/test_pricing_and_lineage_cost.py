import os
import pytest
from app.utils.pricing import extract_usage_metadata, calculate_cost, MODEL_PRICING, round_up_cost
from app.db.database import FirestoreManager
from fake_firestore import FakeFirestoreClient


def test_extract_usage_metadata_from_object():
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


def test_extract_usage_metadata_from_dict():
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


def test_calculate_cost_text_model():
    cost_info = calculate_cost(
        model="gemini-3.7-flash",
        prompt_tokens=1000,
        candidates_tokens=1000,
    )
    # Ceiling rounded to 3 decimal places in backend/db
    assert cost_info["breakdown"]["prompt_cost_usd"] == 0.001
    assert cost_info["breakdown"]["candidates_cost_usd"] == 0.004
    assert cost_info["cost_usd"] == 0.005
    assert cost_info["cost_sgd"] > 0
    assert cost_info["exchange_rate"] > 0
    assert cost_info["total_tokens"] == 2000


def test_calculate_cost_image_model():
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


def test_round_up_cost_ceiling_rule():
    # Micro-cent costs must strictly round up
    assert round_up_cost(0.0001, 3) == 0.001
    assert round_up_cost(0.0401, 3) == 0.041
    assert round_up_cost(0.0400, 3) == 0.040
    assert round_up_cost(0.0, 3) == 0.0


def test_lineage_cost_accumulation():
    fake_db = FakeFirestoreClient()
    db = FirestoreManager(fake_db)

    # 1. Base generation
    base_gen = {
        "id": "gen_base_01",
        "parent_id": None,
        "moodboard_id": None,
        "is_baseline": True,
        "cost_usd": 0.04,
        "tokens": 1500,
        "master_image_path": "/tmp/base.png",
    }
    db.create_generation(user_id="local_dev_user", gen_data=base_gen)

    # 2. Child generation 1
    child_1 = {
        "id": "gen_child_01",
        "parent_id": "gen_base_01",
        "moodboard_id": None,
        "is_baseline": False,
        "cost_usd": 0.04,
        "tokens": 1600,
        "master_image_path": "/tmp/child1.png",
    }
    db.create_generation(user_id="local_dev_user", gen_data=child_1)

    rec_child_1 = db.get_generation("gen_child_01")
    assert rec_child_1["accumulated_cost_usd"] == 0.08
    assert rec_child_1["accumulated_cost_sgd"] > 0
    assert rec_child_1["accumulated_tokens"] == 3100

    # 3. Child generation 2 (refinement of child 1)
    child_2 = {
        "id": "gen_child_02",
        "parent_id": "gen_child_01",
        "moodboard_id": None,
        "is_baseline": False,
        "cost_usd": 0.04,
        "tokens": 1700,
        "master_image_path": "/tmp/child2.png",
    }
    db.create_generation(user_id="local_dev_user", gen_data=child_2)

    rec_child_2 = db.get_generation("gen_child_02")
    assert rec_child_2["accumulated_cost_usd"] == 0.12
    assert rec_child_2["accumulated_tokens"] == 4800


def test_calculate_cost_hydrogen_and_nano_banana_3():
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


def test_extract_usage_metadata_interactions_and_mock_safety():
    from unittest.mock import MagicMock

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

    # Unset MagicMock attributes must not be coerced to 1
    mock_resp = MagicMock()
    assert extract_usage_metadata(mock_resp) == {
        "prompt_token_count": 0,
        "candidates_token_count": 0,
        "total_token_count": 0,
    }
