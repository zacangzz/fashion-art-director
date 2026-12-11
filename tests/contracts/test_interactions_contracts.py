"""Contract tests for GenAI Interactions wire rules, retries, error sanitization, and route parity.

Reading order:
1. Synthetic GenAI error, PDF, and Interactions wire-contract spy helpers.
2. Service wire-contract verification (`test_all_services_obey_genai_interactions_wire_contracts`).
3. Retry and step-extraction contract (`test_create_text_interaction_retries_transient_fails_fast_400_and_extracts_steps`).
4. FastAPI route error-sanitization contract (`test_real_routes_sanitize_genai_sdk_errors_without_leaking_secrets`).
5. Concurrent baseline generation contract (`test_generate_4_baselines_concurrency_unique_seeds_and_worker_failure`).
6. Frontend-to-FastAPI route parity check (`test_frontend_api_client_routes_exist_in_fastapi_app`).
"""

import base64
import io
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import _interactions_errors as interactions_errors
from PIL import Image

from app.db.database import FirestoreManager
from app.dependencies import get_generation_service, get_vision_service
from app.main import app
from app.services.export_service import ExportService
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.services.prop_service import PropService
from app.services.storage_service import StorageService
from app.services.vision_service import VisionService
from app.services.wardrobe_service import WardrobeService
from app.utils.interactions_client import create_text_interaction
from app.utils.telemetry import TelemetryLogger
from fakes import FakeFirestoreClient, make_png_bytes

_IMAGE_MODELS = frozenset({
    "gemini-nano-banana-3",
    "gemini-nano-banana-2.1",
    "gemini-3.1-flash-lite-image",
    "gemini-3.1-flash-image",
    "gemini-3-pro-image",
})
_HYDROGEN_THINKING_LEVELS = frozenset({"low", "medium", "high", "xhigh"})
_NB3_IMAGE_SIZES = frozenset({"1K", "2K", "4K", "8K"})
_LOSSLESS_IMAGE_MIMES = frozenset({"image/png", "image/webp"})


def _make_interactions_error(cls: type[Exception], status_code: int, message: str) -> Exception:
    """Create a synthetic `google.genai` Interactions HTTP exception for tests."""
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1/interactions")
    response = httpx.Response(status_code, request=request)
    return cls(message, response=response, body={"error": {"message": message}})


def _make_minimal_pdf_bytes() -> bytes:
    """Return minimal PDF header/EOF bytes recognized as `application/pdf`."""
    return b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class _ContractInteractionsEndpoint:
    """Spy endpoint enforcing `LESSONS.md` GenAI Interactions wire contracts."""

    def __init__(self, output_png: bytes) -> None:
        self._lock = threading.Lock()
        self._output_png_b64 = base64.b64encode(output_png).decode("utf-8")
        self.calls: List[Dict[str, object]] = []
        self.violations: List[str] = []

    def _record_violation(self, message: str) -> None:
        self.violations.append(message)
        raise AssertionError(message)

    def _validate_call(self, kwargs: Dict[str, object]) -> List[Tuple[int, int]]:
        model = str(kwargs.get("model") or "")
        response_format = kwargs.get("response_format")
        gen_cfg = kwargs.get("generation_config")
        gen_cfg_dict = gen_cfg if isinstance(gen_cfg, dict) else {}
        rf_dict = response_format if isinstance(response_format, dict) else {}

        if response_format is not None:
            rf_type = rf_dict.get("type")
            if rf_type == "json":
                self._record_violation(f"Model '{model}' sent forbidden response_format type='json'.")
            if rf_type == "text" or rf_dict.get("mime_type") == "application/json":
                if rf_type != "text" or rf_dict.get("mime_type") != "application/json":
                    self._record_violation(
                        f"JSON response_format must use type='text' and mime_type='application/json'; got {rf_dict}."
                    )

        if model == "gemini-4-hydrogen":
            if gen_cfg_dict.get("thinking_level") not in _HYDROGEN_THINKING_LEVELS:
                self._record_violation(
                    f"gemini-4-hydrogen requires thinking_level in {_HYDROGEN_THINKING_LEVELS}; got {gen_cfg_dict}."
                )
            if "temperature" in gen_cfg_dict:
                self._record_violation("gemini-4-hydrogen must omit temperature from generation_config.")

        if model == "gemini-nano-banana-3":
            if "max_output_tokens" in gen_cfg_dict:
                self._record_violation("gemini-nano-banana-3 must omit max_output_tokens.")
            if gen_cfg_dict.get("thinking_level") == "low":
                self._record_violation("gemini-nano-banana-3 must not send thinking_level='low'.")
            if rf_dict.get("image_size") not in _NB3_IMAGE_SIZES:
                self._record_violation(
                    f"gemini-nano-banana-3 image_size must be in {_NB3_IMAGE_SIZES}; got {rf_dict}."
                )

        if model == "gemini-3.1-flash-lite-image":
            if rf_dict.get("image_size") != "1K":
                self._record_violation(
                    f"gemini-3.1-flash-lite-image must clamp image_size to '1K'; got {rf_dict}."
                )

        is_image_model = model in _IMAGE_MODELS or rf_dict.get("type") == "image"
        image_dims: List[Tuple[int, int]] = []
        input_payload = kwargs.get("input")
        if isinstance(input_payload, list):
            for block in input_payload:
                if not isinstance(block, dict):
                    continue
                block_type = block.get("type")
                mime_type = block.get("mime_type")
                raw_data = block.get("data")

                decoded_bytes: Optional[bytes] = None
                if isinstance(raw_data, str) and raw_data:
                    decoded_bytes = base64.b64decode(raw_data)

                is_pdf_block = mime_type == "application/pdf" or (
                    decoded_bytes is not None and decoded_bytes.startswith(b"%PDF")
                )
                if is_pdf_block:
                    if block_type != "document" or mime_type != "application/pdf":
                        self._record_violation(
                            f"PDF block must use type='document' and mime_type='application/pdf'; got {block_type}, {mime_type}."
                        )
                    continue

                if is_image_model and block_type == "image":
                    if mime_type not in _LOSSLESS_IMAGE_MIMES:
                        self._record_violation(
                            f"Image model reference block must use lossless PNG/WebP; got {mime_type}."
                        )
                    if decoded_bytes is not None:
                        with Image.open(io.BytesIO(decoded_bytes)) as img:
                            image_dims.append(img.size)

        return image_dims

    def create(self, **kwargs: object) -> SimpleNamespace:
        """Validate one Interactions request and return a matching synthetic response."""
        with self._lock:
            image_dims = self._validate_call(kwargs)
            self.calls.append({
                "model": kwargs.get("model"),
                "kwargs": kwargs,
                "image_dims": image_dims,
            })

        response_format = kwargs.get("response_format")
        rf_dict = response_format if isinstance(response_format, dict) else {}
        usage = {
            "total_input_tokens": 180,
            "total_output_tokens": 90,
            "total_thought_tokens": 15,
        }

        if rf_dict.get("type") == "image" or str(kwargs.get("model") or "") in _IMAGE_MODELS:
            return SimpleNamespace(
                output_image=SimpleNamespace(data=self._output_png_b64),
                output_text="",
                usage=usage,
            )

        payload = {
            "master_prompt": "Tailored editorial look in soft window light",
            "narrative": "Minimalist studio editorial narrative",
            "categories": {"subject_details": ["expressive model"]},
            "conflicts": [],
            "items": [
                {
                    "label": "Silk Blazer",
                    "category": "tops",
                    "bounding_box": [100, 100, 900, 900],
                }
            ],
            "regions": [
                {
                    "id": "reg_1",
                    "label": "Silk Blazer",
                    "category": "tops",
                    "box_2d": [100, 100, 900, 900],
                }
            ],
            "camera_and_perspective_directive": "35mm eye-level alignment",
            "subject_spatial_placement_directive": "Center frame standing pose",
            "photometric_lighting_and_shadow_directive": "Soft natural window key light",
            "unified_scene_synthesis_prompt": "Cohesive editorial studio scene",
        }
        return SimpleNamespace(
            output_text=json.dumps(payload),
            usage=usage,
        )


class _ContractSpyClient:
    """Minimal GenAI client exposing the contract-validating Interactions spy."""

    def __init__(self, output_png: bytes) -> None:
        self.interactions = _ContractInteractionsEndpoint(output_png)


def _build_api_client_with_error_client(
    fake_firestore: FakeFirestoreClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    fake_genai_client: object,
) -> None:
    """Override FastAPI vision and generation services to use `fake_genai_client`."""
    vision_svc = VisionService(
        api_key="fake-test-key-for-unit-tests",
        client=fake_genai_client,  # type: ignore[arg-type]
        telemetry=TelemetryLogger(db=fake_firestore, component="vision"),
    )
    gen_svc = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        client=fake_genai_client,  # type: ignore[arg-type]
        vision_service=vision_svc,
        telemetry=TelemetryLogger(db=fake_firestore, component="generation"),
    )
    app.dependency_overrides[get_vision_service] = lambda: vision_svc
    app.dependency_overrides[get_generation_service] = lambda: gen_svc


def test_all_services_obey_genai_interactions_wire_contracts(
    fake_firestore: FakeFirestoreClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify every service call obeys `LESSONS.md` Interactions API wire contracts."""
    png_200 = make_png_bytes(200, 200)
    png_4k = make_png_bytes(3840, 2160)
    pdf_bytes = _make_minimal_pdf_bytes()
    spy_client = _ContractSpyClient(output_png=png_200)

    vision_svc = VisionService(
        api_key="fake-test-key-for-unit-tests",
        client=spy_client,  # type: ignore[arg-type]
        telemetry=TelemetryLogger(db=fake_firestore, component="vision"),
    )
    image_gen = ImageGenerator(
        client=spy_client,  # type: ignore[arg-type]
        default_model="gemini-nano-banana-3",
        telemetry=TelemetryLogger(db=fake_firestore, component="generation"),
    )
    wardrobe_svc = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        client=spy_client,  # type: ignore[arg-type]
        image_generator=image_gen,
        telemetry=TelemetryLogger(db=fake_firestore, component="wardrobe"),
    )
    prop_svc = PropService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        client=spy_client,  # type: ignore[arg-type]
        image_generator=image_gen,
        telemetry=TelemetryLogger(db=fake_firestore, component="props"),
    )
    export_svc = ExportService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_gen,
    )

    vision_svc.extract_tag_studio_state([png_200, pdf_bytes], prompt="Minimalist tailoring")
    vision_svc.resync_prompt_from_levers(
        narrative="Minimalist studio look",
        categories={"subject_details": [{"label": "model", "enabled": True}]},
    )
    vision_svc.resync_levers_from_prompt(master_prompt="Minimalist editorial portrait")
    vision_svc.check_prompt_conflicts(master_prompt="Soft daylight", narrative="Studio look", categories={})
    vision_svc.analyze_spatial_scene_reprojection(
        subject_image_bytes=png_200,
        background_image_bytes=png_200,
        user_prompt="Align subject near window",
    )

    calls_before_4k = len(spy_client.interactions.calls)
    image_gen.generate_with_metrics(
        prompt="Editorial portrait",
        aspect_ratio="16:9",
        model="gemini-nano-banana-3",
        reference_images=[png_4k],
        image_size="4K",
    )
    nb3_call = spy_client.interactions.calls[calls_before_4k]
    assert (3840, 2160) in nb3_call["image_dims"]

    calls_before_lite = len(spy_client.interactions.calls)
    image_gen.generate_with_metrics(
        prompt="Lite preview portrait",
        aspect_ratio="2:3",
        model="gemini-3.1-flash-lite-image",
        image_size="4K",
    )
    lite_call = spy_client.interactions.calls[calls_before_lite]
    lite_kwargs = lite_call["kwargs"]
    assert isinstance(lite_kwargs, dict)
    assert lite_kwargs["response_format"]["image_size"] == "1K"  # type: ignore[index]

    wardrobe_items = wardrobe_svc.segment_and_save_sheet(png_200, user_id="contract_user")
    assert len(wardrobe_items) == 1
    wardrobe_svc.upscale_garment(item_id=wardrobe_items[0]["id"], user_id="contract_user")

    prop_items = prop_svc.segment_and_save_sheet(png_200, user_id="contract_user")
    assert len(prop_items) == 1
    prop_svc.upscale_prop(item_id=prop_items[0]["id"], user_id="contract_user")

    src_path = storage_service.upload_bytes(
        user_id="contract_user",
        category="generations",
        filename="gen_export_src_master.png",
        data=png_4k,
        content_type="image/png",
    )
    db_manager.create_generation(
        user_id="contract_user",
        gen_data={
            "id": "gen_export_src",
            "aspect_ratio": "16:9",
            "seed": 123456,
            "master_image_path": src_path,
        },
    )
    export_svc.prepare_export_master(generation_id="gen_export_src", user_id="contract_user")

    assert not spy_client.interactions.violations
    assert len(spy_client.interactions.calls) >= 13


def test_create_text_interaction_retries_transient_fails_fast_400_and_extracts_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify retry on 503, fail-fast on 400, and step fallback extraction."""
    sleep_calls: List[float] = []
    monkeypatch.setattr("app.utils.interactions_client.time.sleep", lambda s: sleep_calls.append(s))

    err_503 = _make_interactions_error(interactions_errors.InternalServerError, 503, "Service unavailable")
    ok_resp = SimpleNamespace(
        output_text='{"status": "ok"}',
        usage={"total_input_tokens": 10, "total_output_tokens": 5},
    )
    transient_client = MagicMock()
    transient_client.interactions.create.side_effect = [err_503, ok_resp]

    text_out, usage_out = create_text_interaction(
        transient_client,
        model="gemini-4-hydrogen",
        input_payload="Describe look",
        response_mime_type="application/json",
    )
    assert text_out == '{"status": "ok"}'
    assert usage_out["total_token_count"] == 15
    assert transient_client.interactions.create.call_count == 2
    assert len(sleep_calls) == 1

    err_400 = _make_interactions_error(interactions_errors.BadRequestError, 400, "Invalid argument")
    bad_client = MagicMock()
    bad_client.interactions.create.side_effect = err_400

    with pytest.raises(interactions_errors.BadRequestError):
        create_text_interaction(
            bad_client,
            model="gemini-4-hydrogen",
            input_payload="Bad payload",
            response_mime_type="application/json",
        )
    assert bad_client.interactions.create.call_count == 1
    assert len(sleep_calls) == 1

    steps_client = MagicMock()
    steps_client.interactions.create.return_value = SimpleNamespace(
        output_text=None,
        steps=[{"type": "model_output", "content": [{"text": '{"ok": true}'}]}],
        usage={"total_input_tokens": 12, "total_output_tokens": 8},
    )
    steps_text, _ = create_text_interaction(
        steps_client,
        model="gemini-4-hydrogen",
        input_payload="Extract JSON",
        response_mime_type="application/json",
    )
    assert steps_text == '{"ok": true}'


def test_real_routes_sanitize_genai_sdk_errors_without_leaking_secrets(
    api_client: TestClient,
    fake_firestore: FakeFirestoreClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify real FastAPI routes map GenAI SDK errors cleanly without leaking URLs or keys."""
    monkeypatch.setattr("app.utils.interactions_client.time.sleep", lambda _s: None)
    monkeypatch.setattr("app.services.image_generator.time.sleep", lambda _s: None)

    error_cases = [
        (
            _make_interactions_error(
                interactions_errors.BadRequestError,
                400,
                "Error 400 for api_key=fake-test-key-for-unit-tests; see https://developers.generativeai.google/guide/troubleshooting",
            ),
            400,
        ),
        (
            _make_interactions_error(
                interactions_errors.RateLimitError,
                429,
                "Quota exceeded for fake-test-key-for-unit-tests at https://developers.generativeai.google/guide/troubleshooting",
            ),
            429,
        ),
        (
            _make_interactions_error(
                interactions_errors.NotFoundError,
                404,
                "Requested entity was not found for fake-test-key-for-unit-tests at https://developers.generativeai.google/guide/troubleshooting",
            ),
            404,
        ),
    ]

    for err, expected_status in error_cases:
        failing_client = MagicMock()
        failing_client.interactions.create.side_effect = err
        _build_api_client_with_error_client(
            fake_firestore=fake_firestore,
            db_manager=db_manager,
            storage_service=storage_service,
            fake_genai_client=failing_client,
        )

        mood_resp = api_client.post(
            "/api/moodboard/analyze",
            files=[("files", ("mood.png", sample_png_bytes, "image/png"))],
        )
        assert mood_resp.status_code == expected_status
        assert "https://" not in mood_resp.text
        assert "fake-test-key" not in mood_resp.text
        assert "Traceback" not in mood_resp.text

        gen_resp = api_client.post(
            "/api/generate",
            json={"aspect_ratio": "1:1", "seed_mode": "locked", "seed": 4289102},
        )
        assert gen_resp.status_code == expected_status
        assert "https://" not in gen_resp.text
        assert "fake-test-key" not in gen_resp.text
        assert "Traceback" not in gen_resp.text


def test_generate_4_baselines_concurrency_unique_seeds_and_worker_failure(
    fake_firestore: FakeFirestoreClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify 4 baselines persist unique seeds, signed URLs, positive usage, and fail on worker error."""
    png_b64 = base64.b64encode(sample_png_bytes).decode("utf-8")
    ok_client = MagicMock()
    ok_client.interactions.create.return_value = SimpleNamespace(
        output_image=SimpleNamespace(data=png_b64),
        usage={"total_input_tokens": 250, "total_output_tokens": 100},
    )

    gen_svc = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        client=ok_client,
        telemetry=TelemetryLogger(db=fake_firestore, component="generation"),
    )

    baselines = gen_svc.generate_4_baselines(
        moodboard_id=None,
        state={"master_prompt": "High-fashion studio portrait", "narrative": "Editorial look"},
        aspect_ratio="2:3",
        user_id="baseline_user",
    )
    assert len(baselines) == 4
    assert len({b["seed"] for b in baselines}) == 4

    db_records = db_manager.list_generations(user_id="baseline_user")
    assert len(db_records) == 4
    assert len({rec["id"] for rec in db_records}) == 4

    for item in baselines:
        assert db_manager.get_generation(str(item["id"])) is not None
        parsed_url = urlparse(str(item["image_url"]))
        query = parse_qs(parsed_url.query)
        assert "exp" in query and "sig" in query
        assert float(item["cost_usd"]) > 0  # type: ignore[arg-type]
        assert int(item["tokens"]) > 0  # type: ignore[arg-type]

    call_lock = threading.Lock()
    call_counter = 0

    def _fail_on_third(**_kwargs: object) -> SimpleNamespace:
        nonlocal call_counter
        with call_lock:
            call_counter += 1
            current = call_counter
        if current == 3:
            raise RuntimeError("upstream failure")
        return SimpleNamespace(
            output_image=SimpleNamespace(data=png_b64),
            usage={"total_input_tokens": 250, "total_output_tokens": 100},
        )

    failing_client = MagicMock()
    failing_client.interactions.create.side_effect = _fail_on_third
    failing_svc = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        client=failing_client,
        telemetry=TelemetryLogger(db=fake_firestore, component="generation"),
    )

    with pytest.raises(RuntimeError, match="upstream failure"):
        failing_svc.generate_4_baselines(
            moodboard_id=None,
            state={"master_prompt": "High-fashion studio portrait"},
            aspect_ratio="2:3",
            user_id="baseline_user_fail",
        )


def _collect_route_methods(routes: object, prefix: str = "") -> List[Tuple[str, str]]:
    """Recursively collect `(METHOD, path)` pairs from FastAPI `app.routes`."""
    endpoints: List[Tuple[str, str]] = []
    if not isinstance(routes, list):
        return endpoints
    for route in routes:
        route_path = getattr(route, "path", None)
        if isinstance(route_path, str):
            methods = getattr(route, "methods", None) or {"GET"}
            for method in methods:
                endpoints.append((str(method).upper(), f"{prefix}{route_path}"))
            continue
        original_router = getattr(route, "original_router", None)
        nested_routes = getattr(original_router, "routes", None)
        if isinstance(nested_routes, list):
            include_ctx = getattr(route, "include_context", None)
            ctx_prefix = str(getattr(include_ctx, "prefix", "") or "")
            endpoints.extend(_collect_route_methods(nested_routes, prefix=f"{prefix}{ctx_prefix}"))
    return endpoints


def test_frontend_api_client_routes_exist_in_fastapi_app() -> None:
    """Verify every `(method, /api/...)` call in `apiClient.js` is registered in FastAPI."""
    repo_root = Path(__file__).resolve().parents[2]
    api_client_path = repo_root / "src" / "frontend" / "src" / "services" / "apiClient.js"
    source = api_client_path.read_text(encoding="utf-8")

    matches = list(re.finditer(r"authFetch\(\s*['\"`](/api/[^'\"`]+)['\"`](?:\s*,\s*\{([^}]*)\})?", source, re.DOTALL))
    assert len(matches) > 0

    frontend_endpoints = set()
    for match in matches:
        raw_path = match.group(1)
        options_block = match.group(2) or ""
        method_match = re.search(r"method\s*:\s*['\"]([A-Za-z]+)['\"]", options_block)
        http_method = method_match.group(1).upper() if method_match else "GET"
        norm_path = re.sub(r"\$\{[^}]+\}", "{param}", raw_path.split("?", 1)[0])
        frontend_endpoints.add((http_method, norm_path))

    backend_endpoints = {
        (method, re.sub(r"\{[^}]+\}", "{param}", path))
        for method, path in _collect_route_methods(app.routes)
    }

    missing_endpoints = sorted(frontend_endpoints - backend_endpoints)
    assert not missing_endpoints, f"Frontend apiClient.js references missing FastAPI endpoints: {missing_endpoints}"
