"""Image normalization, ICC profile preservation, mask analysis, and Interactions input block tests.

Reading order:
1. Reference image optimization and sRGB standardization tests.
2. Interactions API image/PDF block preparation and aspect ratio normalization tests.
3. Canvas conformance and binary mask analysis tests.
"""

import base64
import io

from google.genai import types
from PIL import Image

from app.utils.image_utils import (
    analyze_mask_bytes,
    conform_uploaded_image,
    get_standard_srgb_profile_bytes,
    normalize_interaction_aspect_ratio,
    optimize_reference_image,
    prepare_interaction_input,
    standardize_image_to_srgb,
    to_interaction_image_input,
)
from fakes import make_png_bytes


def test_optimize_reference_image_reduces_size() -> None:
    """Verify oversized PNGs are downscaled and re-encoded smaller as WebP."""
    raw_png = make_png_bytes(width=3000, height=2000, color=(200, 100, 50))
    assert len(raw_png) > 0

    opt_bytes, mime = optimize_reference_image(raw_png, max_dimension=1024, target_format="WEBP", quality=85)
    assert mime == "image/webp"
    assert len(opt_bytes) < len(raw_png)

    pil_opt = Image.open(io.BytesIO(opt_bytes))
    assert pil_opt.width <= 1024
    assert pil_opt.height <= 1024


def test_optimize_reference_image_skips_pdf() -> None:
    """Verify PDF bytes pass through untouched with `application/pdf` MIME type."""
    pdf_bytes = b"%PDF-1.5 fake pdf bytes"
    opt_bytes, mime = optimize_reference_image(pdf_bytes)
    assert opt_bytes == pdf_bytes
    assert mime == "application/pdf"


def test_image_optimization_lossless_png_and_icc_retention() -> None:
    """Verify lossless PNG optimization preserves pixel RGB values and attaches sRGB ICC."""
    original_bytes = make_png_bytes(width=100, height=100, color=(142, 88, 210))

    opt_bytes, mime = optimize_reference_image(original_bytes, max_dimension=2048, target_format="PNG")
    assert mime == "image/png"

    re_opened = Image.open(io.BytesIO(opt_bytes))
    assert re_opened.getpixel((50, 50)) == (142, 88, 210)
    assert "icc_profile" in re_opened.info
    assert len(re_opened.info["icc_profile"]) == len(get_standard_srgb_profile_bytes())


def test_standardize_image_to_srgb_embeds_icc_profile() -> None:
    """Verify untagged RGB images receive an embedded sRGB ICC profile."""
    raw_untagged = make_png_bytes(width=50, height=50, color=(200, 100, 50))
    initial = Image.open(io.BytesIO(raw_untagged))
    assert initial.info.get("icc_profile") is None

    std_bytes = standardize_image_to_srgb(raw_untagged, target_format="PNG")
    re_opened = Image.open(io.BytesIO(std_bytes))
    assert "icc_profile" in re_opened.info
    assert len(re_opened.info["icc_profile"]) == len(get_standard_srgb_profile_bytes())


def test_normalize_interaction_aspect_ratio() -> None:
    """Verify custom and standard aspect ratios map to supported Interactions ratios."""
    assert normalize_interaction_aspect_ratio("1.8:1") == "16:9"
    assert normalize_interaction_aspect_ratio("1.85:1") == "16:9"
    assert normalize_interaction_aspect_ratio("2.39:1") == "21:9"
    assert normalize_interaction_aspect_ratio("1:1") == "1:1"
    assert normalize_interaction_aspect_ratio("2:3") == "2:3"
    assert normalize_interaction_aspect_ratio("16:9") == "16:9"
    assert normalize_interaction_aspect_ratio("unknown_ratio") == "16:9"


def test_to_interaction_image_input() -> None:
    """Verify raw PNG bytes serialize cleanly to an Interactions image block."""
    raw_bytes = make_png_bytes(width=800, height=600)
    result = to_interaction_image_input(raw_bytes, optimize=False)
    assert result["type"] == "image"
    assert result["mime_type"] == "image/png"
    assert len(base64.b64decode(result["data"])) == len(raw_bytes)


def test_pdf_inputs_emit_document_blocks_without_mutating_caller() -> None:
    """Verify PDF bytes, dicts, and Parts emit `document` blocks without mutating input dicts."""
    pdf_bytes = b"%PDF-1.5 fake moodboard document"
    expected_b64 = base64.b64encode(pdf_bytes).decode("utf-8")

    for optimize_flag in (True, False):
        block = to_interaction_image_input(pdf_bytes, optimize=optimize_flag)
        assert block == {
            "type": "document",
            "data": expected_b64,
            "mime_type": "application/pdf",
        }

    legacy_dict = {
        "type": "image",
        "mime_type": "application/pdf",
        "data": expected_b64,
    }
    bare_dict = {
        "data": expected_b64,
        "mime_type": "application/pdf",
    }
    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")

    prepared = prepare_interaction_input([
        pdf_bytes,
        bare_dict,
        legacy_dict,
        pdf_part,
        "Extract visual tags",
    ])
    assert isinstance(prepared, list)
    assert len(prepared) == 5
    for idx in range(4):
        assert prepared[idx]["type"] == "document"
        assert prepared[idx]["mime_type"] == "application/pdf"
        assert prepared[idx]["data"] == expected_b64
    assert prepared[4] == {"type": "text", "text": "Extract visual tags"}
    assert legacy_dict["type"] == "image"


def test_png_input_still_emits_image_block() -> None:
    """Verify PNG bytes continue emitting `image` blocks alongside text prompts."""
    raw_bytes = make_png_bytes(width=64, height=64, color=(12, 34, 56))
    prepared = prepare_interaction_input([raw_bytes, "Describe"])
    assert prepared[0]["type"] == "image"
    assert prepared[0]["mime_type"] == "image/png"


def test_conform_uploaded_image_smart_canvas_fit_4_5() -> None:
    """Verify uploaded photos pad cleanly to 4:5 while preserving center pixels and sRGB ICC."""
    raw_bytes = make_png_bytes(width=1651, height=1838, color=(120, 200, 150))
    conformed_bytes, aspect, w, h = conform_uploaded_image(raw_bytes)

    assert aspect == "4:5"
    assert w == 1651
    assert h == 2064
    assert round(w / h, 2) == 0.80

    re_opened = Image.open(io.BytesIO(conformed_bytes))
    assert re_opened.size == (1651, 2064)
    assert re_opened.getpixel((1651 // 2, 2064 // 2)) == (120, 200, 150)
    assert "icc_profile" in re_opened.info
    assert len(re_opened.info["icc_profile"]) == len(get_standard_srgb_profile_bytes())


def test_conform_uploaded_image_downscales_oversized() -> None:
    """Verify oversized uploads downscale proportionally to `max_dimension`."""
    raw_bytes = make_png_bytes(width=4800, height=3200, color=(100, 120, 140))
    conformed_bytes, aspect, w, h = conform_uploaded_image(raw_bytes, max_dimension=3840)

    assert aspect == "3:2"
    assert max(w, h) <= 3840
    assert w == 3840
    assert h == 2560
    assert len(conformed_bytes) > 0


def test_analyze_mask_bytes() -> None:
    """Verify mask coverage percentage and bounding box calculation."""
    img = Image.new("RGB", (100, 100), color="black")
    for y in range(20, 40):
        for x in range(10, 30):
            img.putpixel((x, y), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    stats = analyze_mask_bytes(buf.getvalue())
    assert stats["width"] == 100
    assert stats["height"] == 100
    assert stats["total_pixels"] == 10000
    assert stats["masked_pixels"] == 400
    assert stats["unmasked_pixels"] == 9600
    assert stats["coverage_percentage"] == 4.0
    assert stats["bounding_box"] == {
        "min_x": 10,
        "min_y": 20,
        "max_x": 29,
        "max_y": 39,
        "width": 20,
        "height": 20,
    }
