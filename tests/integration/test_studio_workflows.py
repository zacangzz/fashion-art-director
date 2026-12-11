"""Vertical-slice integration tests wiring real Studio services into FastAPI.

Reading order:
1. Stub GenAI client (`_RecordingInteractions`, `_RoutingGenAIClient`, `_make_routing_genai_client`).
2. Local fixture (`studio_env`) wiring real services to isolated Firestore and storage.
3. End-to-end workflow tests across moodboard, generation, refinement, assets, and export.
"""

import base64
import io
import json
import zipfile
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Dict, Iterator, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.db.database import FirestoreManager
from app.dependencies import (
    get_export_service,
    get_generation_service,
    get_prop_service,
    get_vision_service,
    get_wardrobe_service,
)
from app.main import app
from app.services.export_service import ExportService
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.services.prop_service import PropService
from app.services.storage_service import StorageService
from app.services.vision_service import VALID_CATEGORIES, VisionService
from app.services.wardrobe_service import WardrobeService
from app.utils.telemetry import TelemetryLogger
from fakes import make_png_bytes


@dataclass(frozen=True)
class _RecordedCall:
    """Captures kwargs passed to a single stubbed `interactions.create` call."""

    model: str
    response_type: Optional[str]
    schema_title: Optional[str]
    system_instruction: str
    input_payload: object
    kwargs: Dict[str, object]


def _make_binary_mask_bytes(width: int = 120, height: int = 120) -> bytes:
    """Creates a black PNG mask with a centered white square region."""
    img = Image.new("L", (width, height), color=0)
    for y in range(height // 4, (3 * height) // 4):
        for x in range(width // 4, (3 * width) // 4):
            img.putpixel((x, y), 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _extract_input_text(input_payload: object) -> str:
    """Flattens text parts from a string or list Interactions API input payload."""
    if isinstance(input_payload, str):
        return input_payload
    if isinstance(input_payload, list):
        parts: List[str] = []
        for item in input_payload:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(parts)
    return ""


def _count_image_blocks(input_payload: object) -> int:
    """Counts image content blocks inside an Interactions API input payload."""
    if not isinstance(input_payload, list):
        return 0
    return sum(
        1
        for item in input_payload
        if isinstance(item, dict) and item.get("type") == "image" and bool(item.get("data"))
    )


def _sample_categories_payload() -> Dict[str, List[Dict[str, str]]]:
    """Builds a minimal valid 9-category tag payload for moodboard and resync stubs."""
    return {
        cat: [{"label": f"curated {cat.replace('_', ' ')} detail"}]
        for cat in VALID_CATEGORIES
    }


def _default_conflicts_payload() -> List[Dict[str, object]]:
    """Returns sample LLM conflicts with non-standard severity values."""
    return [
        {
            "id": "conf_1",
            "severity": "critical",
            "conflicting_elements": ["midday desert sun", "candlelit studio"],
            "categories": ["lighting"],
            "explanation": "Direct midday sun clashes with dim candlelight.",
            "recommendation": "Select one primary lighting setup.",
        },
        {
            "id": "conf_2",
            "severity": "HIGH",
            "conflicting_elements": ["winter wool parka", "summer beachwear"],
            "categories": ["wardrobe_hair"],
            "explanation": "Seasonal garments clash across the outfit.",
            "recommendation": "Align garments to one season.",
        },
    ]


class _RecordingInteractions:
    """Routing stub for `genai.Client.interactions` returning realistic payloads."""

    def __init__(
        self,
        png_bytes: bytes,
        conflicts_payload: Optional[List[Dict[str, object]]] = None,
    ) -> None:
        self._b64_png = base64.b64encode(png_bytes).decode("utf-8")
        self.conflicts_payload: List[Dict[str, object]] = (
            list(conflicts_payload) if conflicts_payload is not None else []
        )
        self.calls: List[_RecordedCall] = []

    def _build_json_response(
        self,
        schema_title: Optional[str],
        system_instruction: str,
        input_text: str,
    ) -> str:
        if schema_title == "WardrobeSegmentationResult":
            return json.dumps({
                "items": [
                    {
                        "label": "Camel Wool Blazer",
                        "category": "outerwear",
                        "box_2d": [100, 120, 880, 880],
                        "bounding_box": [100, 120, 880, 880],
                    }
                ]
            })

        if schema_title == "GarmentExtractedDetails":
            return json.dumps({
                "garment_type": "Tailored Blazer",
                "primary_color": "Camel",
                "secondary_colors": ["Espresso"],
                "fabric_texture": "Brushed virgin wool",
                "has_graphic_or_print": False,
                "has_text_or_logo": False,
                "exact_text_content": [],
            })

        if schema_title == "ClothingRegionDetectionResult":
            return json.dumps({
                "regions": [
                    {
                        "id": "reg_1",
                        "label": "Upper Garment - Blazer",
                        "category": "outerwear",
                        "box_2d": [180, 220, 620, 780],
                    }
                ]
            })

        if schema_title == "PropSegmentationResult":
            return json.dumps({
                "items": [
                    {
                        "label": "Fluted Ceramic Vase",
                        "category": "decor",
                        "box_2d": [120, 150, 860, 850],
                    }
                ]
            })

        if schema_title == "PropExtractedDetails":
            return json.dumps({
                "prop_type": "Fluted Ceramic Vase",
                "materials": ["Matte glazed stoneware"],
                "primary_color": "Warm Ivory",
                "surface_finish": "Matte ribbed glaze",
                "has_text_or_logo": False,
                "exact_text_content": [],
                "geometry_and_form": "Tall fluted cylinder",
            })

        if "conflicting, contradictory" in system_instruction or "review the following visual direction for conflicts" in input_text:
            return json.dumps({"conflicts": self.conflicts_payload})

        if "directly from the user's active 9-category visual levers" in system_instruction:
            return json.dumps({
                "master_prompt": "Editorial studio portrait lit by soft directional window light.",
                "narrative": "Refined editorial portrait with calibrated contrast.",
                "conflicts": self.conflicts_payload,
            })

        if "extract fine-grained, hyper-specific visual lever tags" in system_instruction:
            return json.dumps({
                "narrative": "Structured 9-category visual breakdown from prompt.",
                "categories": _sample_categories_payload(),
                "conflicts": self.conflicts_payload,
            })

        if "3D perspective re-projection" in system_instruction:
            return json.dumps({
                "camera_and_perspective_directive": "35mm eye-level frame aligned toward background window.",
                "subject_spatial_placement_directive": "Position subject naturally at floor plane (0.5, 0.65).",
                "photometric_lighting_and_shadow_directive": "Match soft directional window key light and contact shadows.",
                "unified_scene_synthesis_prompt": "Cohesive editorial portrait inside the sunlit studio room.",
            })

        if "9-category" in system_instruction or "moodboard images" in system_instruction:
            return json.dumps({
                "master_prompt": "Editorial lookbook scene in soft daylight with tailored wool silhouettes.",
                "narrative": "Warm minimalist editorial study combining architectural lines and textured wool.",
                "categories": _sample_categories_payload(),
                "conflicts": [],
            })

        if "DROPPED GARMENT PINS" in input_text:
            return json.dumps({
                "grounded_pins": [
                    {
                        "pin_number": 1,
                        "target_subject": "Primary model in center frame",
                        "body_location": "upper garment area",
                        "spatial_anchor": "mid-center quadrant",
                        "current_attire": "lightweight shirt",
                    }
                ],
                "unmodified_subjects_guardrail": "Preserve facial identity, hair, and background.",
            })

        if "PLACED PROP BOUNDING BOXES" in input_text:
            return json.dumps({
                "grounded_props": [
                    {
                        "pin_number": 1,
                        "host_surface": "Resting on the foreground plinth",
                        "spatial_anchor": "midground center quadrant",
                        "relative_scale": "medium tabletop proportion",
                        "lighting_and_shadow": "soft directional contact shadow",
                        "depth_occlusion": "Midground placement with natural overlap",
                    }
                ],
                "scene_preservation_guardrail": "Preserve subject identity, wardrobe, and architecture.",
            })

        if "Master Scene Description" in input_text:
            return (
                "Candid editorial photograph of a primary model standing in soft daylight "
                "against an architectural plaster wall with balanced neutral tones."
            )

        return json.dumps({"status": "ok"})

    def create(self, **kwargs: object) -> SimpleNamespace:
        """Handles text/JSON and image generation calls from real Studio services."""
        raw_fmt = kwargs.get("response_format")
        resp_fmt: Dict[str, object] = raw_fmt if isinstance(raw_fmt, dict) else {}
        resp_type = str(resp_fmt.get("type")) if resp_fmt.get("type") else None
        raw_schema = resp_fmt.get("schema")
        schema_title = str(raw_schema.get("title")) if isinstance(raw_schema, dict) and raw_schema.get("title") else None

        sys_instr = str(kwargs.get("system_instruction") or "")
        input_payload = kwargs.get("input")
        input_text = _extract_input_text(input_payload)

        self.calls.append(
            _RecordedCall(
                model=str(kwargs.get("model") or ""),
                response_type=resp_type,
                schema_title=schema_title,
                system_instruction=sys_instr,
                input_payload=input_payload,
                kwargs=dict(kwargs),
            )
        )

        if resp_type == "image":
            usage = SimpleNamespace(
                total_input_tokens=640,
                total_output_tokens=1120,
                total_thought_tokens=60,
                total_tokens=1820,
            )
            return SimpleNamespace(
                output_image=SimpleNamespace(data=self._b64_png),
                output_text="",
                usage=usage,
            )

        text_payload = self._build_json_response(schema_title, sys_instr, input_text)
        usage = SimpleNamespace(
            total_input_tokens=320,
            total_output_tokens=180,
            total_thought_tokens=40,
            total_tokens=540,
        )
        return SimpleNamespace(
            output_image=None,
            output_text=text_payload,
            usage=usage,
        )


class _RoutingGenAIClient:
    """Minimal GenAI Client double exposing `.interactions.create`."""

    def __init__(self, png_bytes: bytes) -> None:
        self.interactions = _RecordingInteractions(png_bytes)


def _make_routing_genai_client(png_bytes: Optional[bytes] = None) -> _RoutingGenAIClient:
    """Constructs a routing GenAI Client stub backed by valid PNG bytes."""
    return _RoutingGenAIClient(png_bytes or make_png_bytes(120, 120))


def _assert_signed_image_fetches(client: TestClient, url: str) -> bytes:
    """Asserts a URL carries HMAC query parameters and returns 200 OK PNG bytes."""
    assert "exp=" in url and "sig=" in url, f"Expected signed URL, got: {url}"
    resp = client.get(url)
    assert resp.status_code == 200, f"GET {url} failed: {resp.status_code} {resp.text}"
    assert resp.content.startswith(b"\x89PNG"), f"Expected PNG bytes from {url}"
    return resp.content


@pytest.fixture
def studio_env(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> Iterator[Tuple[TestClient, _RoutingGenAIClient, FirestoreManager]]:
    """Wires real backend services into `api_client` with only `genai.Client` stubbed."""
    genai_client = _make_routing_genai_client()
    telemetry_db = db_manager.db

    image_generator = ImageGenerator(
        client=genai_client,  # type: ignore[arg-type]
        default_model="gemini-nano-banana-3",
        telemetry=TelemetryLogger(db=telemetry_db, component="generation"),
    )
    vision_service = VisionService(
        api_key="fake-test-key-for-unit-tests",
        model_name="gemini-4-hydrogen",
        client=genai_client,  # type: ignore[arg-type]
        telemetry=TelemetryLogger(db=telemetry_db, component="vision"),
    )
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        vision_model="gemini-4-hydrogen",
        imagen_model="gemini-nano-banana-3",
        client=genai_client,  # type: ignore[arg-type]
        image_generator=image_generator,
        telemetry=TelemetryLogger(db=telemetry_db, component="wardrobe"),
    )
    prop_service = PropService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        vision_model="gemini-4-hydrogen",
        imagen_model="gemini-nano-banana-3",
        client=genai_client,  # type: ignore[arg-type]
        image_generator=image_generator,
        telemetry=TelemetryLogger(db=telemetry_db, component="props"),
    )
    generation_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-test-key-for-unit-tests",
        model_name="gemini-nano-banana-3",
        wardrobe_service=wardrobe_service,
        prop_service=prop_service,
        vision_service=vision_service,
        client=genai_client,  # type: ignore[arg-type]
        image_generator=image_generator,
        telemetry=TelemetryLogger(db=telemetry_db, component="generation"),
    )
    export_service = ExportService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
    )

    app.dependency_overrides[get_vision_service] = lambda: vision_service
    app.dependency_overrides[get_wardrobe_service] = lambda: wardrobe_service
    app.dependency_overrides[get_prop_service] = lambda: prop_service
    app.dependency_overrides[get_generation_service] = lambda: generation_service
    app.dependency_overrides[get_export_service] = lambda: export_service

    yield api_client, genai_client, db_manager


def test_moodboard_analyze_generate_baselines_and_fetch_signed_images(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
    sample_png_bytes: bytes,
) -> None:
    """Verifies moodboard PNG+PDF analysis, 4-baseline generation, history, and lineage."""
    client, _, db_manager = studio_env
    pdf_bytes = b"%PDF-1.5\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"

    analyze_resp = client.post(
        "/api/moodboard/analyze",
        files=[
            ("files", ("lookbook.png", sample_png_bytes, "image/png")),
            ("files", ("brief.pdf", pdf_bytes, "application/pdf")),
        ],
        data={"prompt": "Minimalist wool editorial in soft morning daylight"},
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    analyze_data = analyze_resp.json()
    moodboard_id = analyze_data["moodboard_id"]
    assert db_manager.get_moodboard(moodboard_id) is not None
    assert len(analyze_data["extracted_chips"]) >= len(VALID_CATEGORIES)

    baselines_resp = client.post(
        "/api/moodboard/generate-baselines",
        json={
            "moodboard_id": moodboard_id,
            "master_prompt": analyze_data["master_prompt"],
            "narrative": analyze_data["narrative"],
            "categories": analyze_data["categories"],
            "aspect_ratio": "2:3",
        },
    )
    assert baselines_resp.status_code == 200, baselines_resp.text
    baselines = baselines_resp.json()["baselines"]
    assert len(baselines) == 4
    seeds = {b["seed"] for b in baselines}
    assert len(seeds) == 4

    for baseline in baselines:
        _assert_signed_image_fetches(client, baseline["image_url"])

    history_resp = client.get("/api/history")
    assert history_resp.status_code == 200, history_resp.text
    history_items = history_resp.json()["generations"]
    assert len(history_items) == 4
    for item in history_items:
        _assert_signed_image_fetches(client, item["master_image_url"])

    first_id = baselines[0]["id"]
    lineage_resp = client.get(f"/api/generations/{first_id}/lineage")
    assert lineage_resp.status_code == 200, lineage_resp.text
    lineage = lineage_resp.json()
    assert lineage["root_id"] == first_id
    for node in lineage["ancestors"] + lineage["descendants"]:
        _assert_signed_image_fetches(client, node["master_image_url"])

    assert db_manager.get_user_daily_spend_usd("local_dev_user") > 0

    combo_resp = client.post(
        "/api/moodboard/analyze-and-baselines",
        files=[("files", ("lookbook_combo.png", sample_png_bytes, "image/png"))],
        data={"prompt": "Minimalist wool editorial"},
    )
    assert combo_resp.status_code == 200, combo_resp.text
    combo_baselines = combo_resp.json()["baselines"]
    assert len(combo_baselines) == 4
    for baseline in combo_baselines:
        _assert_signed_image_fetches(client, baseline["image_url"])


def test_legacy_generate_and_fine_tune_vertical_slice(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
) -> None:
    """Verifies legacy generation followed by seed-locked fine-tuning with parent image ref."""
    client, genai_client, _ = studio_env

    gen_resp = client.post(
        "/api/generate",
        json={
            "imagen_model": "gemini-nano-banana-3",
            "aspect_ratio": "2:3",
            "seed_mode": "locked",
            "seed": 4289102,
            "prompt_json": {
                "narrative": "Tailored camel overcoat in sunlit courtyard",
                "categories": _sample_categories_payload(),
            },
        },
    )
    assert gen_resp.status_code == 200, gen_resp.text
    gen_data = gen_resp.json()
    parent_id = gen_data["generation_id"]
    _assert_signed_image_fetches(client, gen_data["master_image_url"])

    calls_before = len(genai_client.interactions.calls)
    ft_resp = client.post(
        "/api/generate/fine-tune",
        json={
            "parent_id": parent_id,
            "narrative": "Tailored camel overcoat with warmer golden hour rim light",
            "categories": _sample_categories_payload(),
            "seed_mode": "locked",
            "seed": 4289102,
            "use_image_reference": True,
            "aspect_ratio": "2:3",
            "imagen_model": "gemini-nano-banana-3",
        },
    )
    assert ft_resp.status_code == 200, ft_resp.text
    ft_data = ft_resp.json()
    _assert_signed_image_fetches(client, ft_data["image_url"])

    new_calls = genai_client.interactions.calls[calls_before:]
    assert len(new_calls) == 1
    assert _count_image_blocks(new_calls[0].input_payload) >= 1


def test_direct_upload_refine_background_spatial_inpaint_and_conversation_flow(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
    sample_png_bytes: bytes,
) -> None:
    """Verifies direct upload, background upload, 2-pass spatial refine, conversation, and inpaint."""
    client, genai_client, _ = studio_env

    upload_resp = client.post(
        "/api/moodboard/upload-direct-photo",
        files={"file": ("subject.png", sample_png_bytes, "image/png")},
        data={"aspect_ratio": "2:3"},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    upload_data = upload_resp.json()
    parent_id = upload_data["generation_id"]
    _assert_signed_image_fetches(client, upload_data["image_url"])

    bg_resp = client.post(
        "/api/backgrounds/upload",
        files={"file": ("studio_room.png", make_png_bytes(160, 120, (220, 215, 210)), "image/png")},
    )
    assert bg_resp.status_code == 200, bg_resp.text
    bg_data = bg_resp.json()
    bg_id = bg_data["id"]
    _assert_signed_image_fetches(client, bg_data["image_url"])
    _assert_signed_image_fetches(client, bg_data["thumbnail_url"])

    calls_before_refine = len(genai_client.interactions.calls)
    refine_resp = client.post(
        "/api/refine",
        json={
            "parent_id": parent_id,
            "prompt": "Place the subject beside the sunlit window",
            "background_reference_id": bg_id,
            "spatial_staging": {
                "subject_x": 0.45,
                "subject_y": 0.65,
                "camera_angle": "facing_window",
                "focal_length_mm": 35,
                "zoom_level": "environmental",
            },
            "aspect_ratio": "2:3",
        },
    )
    assert refine_resp.status_code == 200, refine_resp.text
    refine_data = refine_resp.json()
    conv_id = refine_data["conversation_id"]
    _assert_signed_image_fetches(client, refine_data["image_url"])

    refine_calls = genai_client.interactions.calls[calls_before_refine:]
    vision_calls = [c for c in refine_calls if c.response_type == "text"]
    image_calls = [c for c in refine_calls if c.response_type == "image"]
    assert len(vision_calls) == 1
    assert len(image_calls) == 1
    assert _count_image_blocks(vision_calls[0].input_payload) == 2
    assert _count_image_blocks(image_calls[0].input_payload) == 2

    conv_resp = client.get(f"/api/conversations/{conv_id}")
    assert conv_resp.status_code == 200, conv_resp.text
    messages = conv_resp.json()["messages"]
    assert [m["role"] for m in messages] == ["baseline", "user"]
    for msg in messages:
        _assert_signed_image_fetches(client, msg["image_url"])

    mask_bytes = _make_binary_mask_bytes(120, 120)
    inpaint_resp = client.post(
        "/api/inpaint",
        files=[
            ("image", ("source.png", sample_png_bytes, "image/png")),
            ("mask", ("mask.png", mask_bytes, "image/png")),
        ],
        data={
            "prompt": "Replace jacket lapel with satin shawl collar",
            "generation_id": refine_data["generation_id"],
            "aspect_ratio": "2:3",
        },
    )
    assert inpaint_resp.status_code == 200, inpaint_resp.text
    inpaint_data = inpaint_resp.json()
    inpaint_id = inpaint_data["generation_id"]
    _assert_signed_image_fetches(client, inpaint_data["image_url"])
    _assert_signed_image_fetches(client, inpaint_data["mask_url"])

    restore_resp = client.post(f"/api/generations/{inpaint_id}/restore")
    assert restore_resp.status_code == 200, restore_resp.text
    restored = restore_resp.json()
    _assert_signed_image_fetches(client, restored["master_image_url"])
    assert restored["mask_image_url"] is not None
    _assert_signed_image_fetches(client, restored["mask_image_url"])


def test_wardrobe_upload_upscale_detect_and_compose_vertical_slice(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
    sample_png_bytes: bytes,
) -> None:
    """Verifies wardrobe upload, upscale, clothing region detection, and composition."""
    client, _, _ = studio_env

    base_resp = client.post(
        "/api/moodboard/upload-direct-photo",
        files={"file": ("model.png", sample_png_bytes, "image/png")},
        data={"aspect_ratio": "2:3"},
    )
    assert base_resp.status_code == 200, base_resp.text
    parent_id = base_resp.json()["generation_id"]

    upload_resp = client.post(
        "/api/wardrobe/upload",
        files={"file": ("lookbook_sheet.png", sample_png_bytes, "image/png")},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    items = upload_resp.json()["items"]
    assert len(items) == 1
    item = items[0]
    _assert_signed_image_fetches(client, item["image_url"])

    upscale_resp = client.post(f"/api/wardrobe/items/{item['id']}/upscale")
    assert upscale_resp.status_code == 200, upscale_resp.text
    upscale_data = upscale_resp.json()
    _assert_signed_image_fetches(client, upscale_data["upscaled_image_url"])

    img_redirect = client.get(f"/api/wardrobe/items/{item['id']}/image", follow_redirects=False)
    assert img_redirect.status_code == 307
    _assert_signed_image_fetches(client, img_redirect.headers["location"])

    upscaled_redirect = client.get(f"/api/wardrobe/items/{item['id']}/upscaled-image", follow_redirects=False)
    assert upscaled_redirect.status_code == 307
    _assert_signed_image_fetches(client, upscaled_redirect.headers["location"])

    detect_resp = client.post(
        "/api/wardrobe/detect-regions",
        json={"generation_id": parent_id},
    )
    assert detect_resp.status_code == 200, detect_resp.text
    regions = detect_resp.json()["regions"]
    assert len(regions) >= 1

    compose_resp = client.post(
        "/api/wardrobe/compose",
        json={
            "parent_id": parent_id,
            "assignments": [
                {
                    "wardrobe_item_id": item["id"],
                    "pin_number": 1,
                    "drop_position": {"x": 0.5, "y": 0.45},
                    "target_description": regions[0]["label"],
                    "item_label": item["label"],
                    "category": item["category"],
                }
            ],
            "aspect_ratio": "2:3",
        },
    )
    assert compose_resp.status_code == 200, compose_resp.text
    _assert_signed_image_fetches(client, compose_resp.json()["image_url"])


def test_props_upload_upscale_and_compose_vertical_slice(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
    sample_png_bytes: bytes,
) -> None:
    """Verifies prop sheet upload, single prop upload, upscaling, and scene composition."""
    client, _, _ = studio_env

    base_resp = client.post(
        "/api/moodboard/upload-direct-photo",
        files={"file": ("scene.png", sample_png_bytes, "image/png")},
        data={"aspect_ratio": "2:3"},
    )
    assert base_resp.status_code == 200, base_resp.text
    parent_id = base_resp.json()["generation_id"]

    sheet_resp = client.post(
        "/api/props/upload-sheet",
        files={"file": ("props_sheet.png", sample_png_bytes, "image/png")},
    )
    assert sheet_resp.status_code == 200, sheet_resp.text
    sheet_items = sheet_resp.json()["items"]
    assert len(sheet_items) == 1
    _assert_signed_image_fetches(client, sheet_items[0]["image_url"])

    single_resp = client.post(
        "/api/props/upload-single",
        files={"file": ("ceramic_vase.png", sample_png_bytes, "image/png")},
        data={"category": "decor"},
    )
    assert single_resp.status_code == 200, single_resp.text
    single_items = single_resp.json()["items"]
    assert len(single_items) == 1
    prop_item = single_items[0]
    _assert_signed_image_fetches(client, prop_item["image_url"])

    upscale_resp = client.post(f"/api/props/items/{prop_item['id']}/upscale")
    assert upscale_resp.status_code == 200, upscale_resp.text
    _assert_signed_image_fetches(client, upscale_resp.json()["upscaled_image_url"])

    prop_img_redirect = client.get(f"/api/props/items/{prop_item['id']}/image", follow_redirects=False)
    assert prop_img_redirect.status_code == 307
    _assert_signed_image_fetches(client, prop_img_redirect.headers["location"])

    prop_upscaled_redirect = client.get(f"/api/props/items/{prop_item['id']}/upscaled-image", follow_redirects=False)
    assert prop_upscaled_redirect.status_code == 307
    _assert_signed_image_fetches(client, prop_upscaled_redirect.headers["location"])

    compose_resp = client.post(
        "/api/props/compose",
        json={
            "parent_id": parent_id,
            "assignments": [
                {
                    "prop_item_id": prop_item["id"],
                    "pin_number": 1,
                    "bounding_box": {"ymin": 0.45, "xmin": 0.4, "ymax": 0.75, "xmax": 0.65},
                    "scale_preset": "medium",
                    "item_label": prop_item["label"],
                    "category": prop_item["category"],
                }
            ],
            "aspect_ratio": "2:3",
        },
    )
    assert compose_resp.status_code == 200, compose_resp.text
    _assert_signed_image_fetches(client, compose_resp.json()["image_url"])


def test_export_prepare_and_bundle_formats_and_errors(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
    sample_png_bytes: bytes,
) -> None:
    """Verifies 4K export preparation, PNG/JPEG/WEBP ZIP bundles, and error statuses."""
    client, _, _ = studio_env

    base_resp = client.post(
        "/api/moodboard/upload-direct-photo",
        files={"file": ("master.png", sample_png_bytes, "image/png")},
        data={"aspect_ratio": "2:3"},
    )
    assert base_resp.status_code == 200, base_resp.text
    gen_id = base_resp.json()["generation_id"]

    prep_resp = client.post(
        "/api/export/prepare",
        json={"generation_id": gen_id},
    )
    assert prep_resp.status_code == 200, prep_resp.text
    prep_data = prep_resp.json()
    _assert_signed_image_fetches(client, prep_data["master_image_url"])
    export_gen_id = prep_data["export_generation_id"]

    expected_exts = {
        "PNG": ".png",
        "JPEG": ".jpg",
        "WEBP": ".webp",
    }
    for fmt, ext in expected_exts.items():
        bundle_resp = client.post(
            "/api/export/bundle",
            json={"generation_id": export_gen_id, "format": fmt},
        )
        assert bundle_resp.status_code == 200, bundle_resp.text
        with zipfile.ZipFile(io.BytesIO(bundle_resp.content)) as zf:
            names = zf.namelist()
            assert len(names) == 10
            assert "manifest.json" in names
            image_entries = [n for n in names if n != "manifest.json"]
            assert len(image_entries) == 9
            assert all(n.endswith(ext) for n in image_entries)

    bad_fmt_resp = client.post(
        "/api/export/bundle",
        json={"generation_id": export_gen_id, "format": "BMP"},
    )
    assert bad_fmt_resp.status_code == 400

    missing_resp = client.post(
        "/api/export/bundle",
        json={"generation_id": "nonexistent_gen_999", "format": "PNG"},
    )
    assert missing_resp.status_code == 404


def test_conflict_and_resync_routes_normalize_nonstandard_llm_severity(
    studio_env: Tuple[TestClient, _RoutingGenAIClient, FirestoreManager],
) -> None:
    """Verifies conflict check and resync endpoints normalize critical/HIGH severities to error."""
    client, genai_client, _ = studio_env
    genai_client.interactions.conflicts_payload = _default_conflicts_payload()
    sample_cats = _sample_categories_payload()

    conflicts_resp = client.post(
        "/api/moodboard/check-conflicts",
        json={
            "master_prompt": "Midday sun inside candlelit room",
            "narrative": "Editorial clash test",
            "categories": sample_cats,
        },
    )
    assert conflicts_resp.status_code == 200, conflicts_resp.text
    conflicts = conflicts_resp.json()["conflicts"]
    assert len(conflicts) == 2
    assert all(c["severity"] == "error" for c in conflicts)

    resync_prompt_resp = client.post(
        "/api/moodboard/resync-prompt",
        json={
            "narrative": "Editorial clash test",
            "categories": sample_cats,
            "previous_master_prompt": "Previous prompt",
        },
    )
    assert resync_prompt_resp.status_code == 200, resync_prompt_resp.text
    prompt_conflicts = resync_prompt_resp.json()["conflicts"]
    assert len(prompt_conflicts) == 2
    assert all(c["severity"] == "error" for c in prompt_conflicts)

    resync_levers_resp = client.post(
        "/api/moodboard/resync-levers",
        json={
            "master_prompt": "Midday sun inside candlelit room",
            "narrative": "Editorial clash test",
            "categories": sample_cats,
        },
    )
    assert resync_levers_resp.status_code == 200, resync_levers_resp.text
    lever_conflicts = resync_levers_resp.json()["conflicts"]
    assert len(lever_conflicts) == 2
    assert all(c["severity"] == "error" for c in lever_conflicts)
