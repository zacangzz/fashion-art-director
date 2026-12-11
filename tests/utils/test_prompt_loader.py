"""Prompt asset loading and safety-filter sanitization tests.

Reading order:
1. Prompt asset presence and template placeholders (`test_prompt_assets_are_loaded_and_composed`).
2. Safety sanitization scrubbing and fashion-phrase preservation tests.
"""

from app.utils.prompt_loader import (
    CHECK_CONFLICTS_SYSTEM_PROMPT,
    DEFAULT_NEGATIVE_PROMPT,
    EXTRACTION_SYSTEM_PROMPT,
    IMAGE_GENERATION_SUFFIX,
    INPAINT_SUFFIX,
    INPAINT_SYSTEM_PROMPT,
    PHOTO_INGESTION_SYSTEM_PROMPT,
    PROP_COMPOSITION_SYSTEM_PROMPT,
    RESYNC_LEVERS_FROM_PROMPT_SYSTEM,
    RESYNC_LEVERS_FROM_PROMPT_TEMPLATE,
    RESYNC_MASTER_PROMPT_SYSTEM,
    RESYNC_MASTER_PROMPT_TEMPLATE,
    RESYNC_PROMPT_FROM_LEVERS_SYSTEM,
    RESYNC_PROMPT_FROM_LEVERS_TEMPLATE,
    USER_BASELINE_TEMPLATE,
    WARDROBE_COMPOSITION_SYSTEM_PROMPT,
    sanitize_prompt_for_safety,
)


def test_prompt_assets_are_loaded_and_composed() -> None:
    """Verify all system prompts, templates, and defaults load with expected placeholders."""
    assert "categories" in EXTRACTION_SYSTEM_PROMPT
    assert "subject_details" in EXTRACTION_SYSTEM_PROMPT
    assert "wardrobe_hair" in EXTRACTION_SYSTEM_PROMPT
    assert "camera_optics" in EXTRACTION_SYSTEM_PROMPT
    assert "e.g." not in EXTRACTION_SYSTEM_PROMPT
    assert "realistic teeth texture" in EXTRACTION_SYSTEM_PROMPT
    assert "Nano Banana" in EXTRACTION_SYSTEM_PROMPT
    assert "gemini-nano-banana-3" in EXTRACTION_SYSTEM_PROMPT
    assert "STRUCTURED SEQUENTIAL PROSE" in EXTRACTION_SYSTEM_PROMPT
    assert "HYPER-SPECIFICITY" in EXTRACTION_SYSTEM_PROMPT
    assert "Creative Intent & Scene Context" in EXTRACTION_SYSTEM_PROMPT
    assert "1 or more" in EXTRACTION_SYSTEM_PROMPT
    assert "1 to 5" not in EXTRACTION_SYSTEM_PROMPT
    assert "Imagen" not in EXTRACTION_SYSTEM_PROMPT

    assert "{USER_PROMPT}" in USER_BASELINE_TEMPLATE
    assert "realistic teeth texture" in USER_BASELINE_TEMPLATE
    assert "Nano Banana" in USER_BASELINE_TEMPLATE
    assert "gemini-nano-banana-3" in USER_BASELINE_TEMPLATE
    assert "structured sequential prose" in USER_BASELINE_TEMPLATE

    assert "Nano Banana" in RESYNC_MASTER_PROMPT_SYSTEM
    assert "gemini-nano-banana-3" in RESYNC_MASTER_PROMPT_SYSTEM
    assert "STRUCTURED SEQUENTIAL PROSE" in RESYNC_MASTER_PROMPT_SYSTEM
    assert "HYPER-SPECIFICITY" in RESYNC_MASTER_PROMPT_SYSTEM
    assert "1 or more" in RESYNC_MASTER_PROMPT_SYSTEM
    assert "Imagen" not in RESYNC_MASTER_PROMPT_SYSTEM
    assert "{PREVIOUS_MASTER_PROMPT}" in RESYNC_MASTER_PROMPT_TEMPLATE
    assert "{UPDATED_CATEGORIES_JSON}" in RESYNC_MASTER_PROMPT_TEMPLATE
    assert "Nano Banana" in RESYNC_MASTER_PROMPT_TEMPLATE

    assert "Nano Banana" in RESYNC_PROMPT_FROM_LEVERS_SYSTEM
    assert "gemini-nano-banana-3" in RESYNC_PROMPT_FROM_LEVERS_SYSTEM
    assert "STRUCTURED SEQUENTIAL PROSE" in RESYNC_PROMPT_FROM_LEVERS_SYSTEM
    assert "Imagen" not in RESYNC_PROMPT_FROM_LEVERS_SYSTEM
    assert "{CATEGORIES_JSON}" in RESYNC_PROMPT_FROM_LEVERS_TEMPLATE
    assert "Nano Banana" in RESYNC_PROMPT_FROM_LEVERS_TEMPLATE

    assert "Nano Banana" in RESYNC_LEVERS_FROM_PROMPT_SYSTEM
    assert "gemini-nano-banana-3" in RESYNC_LEVERS_FROM_PROMPT_SYSTEM
    assert "HYPER-SPECIFICITY" in RESYNC_LEVERS_FROM_PROMPT_SYSTEM
    assert "1 or more" in RESYNC_LEVERS_FROM_PROMPT_SYSTEM
    assert "Imagen" not in RESYNC_LEVERS_FROM_PROMPT_SYSTEM
    assert "{MASTER_PROMPT}" in RESYNC_LEVERS_FROM_PROMPT_TEMPLATE
    assert "Nano Banana" in RESYNC_LEVERS_FROM_PROMPT_TEMPLATE

    assert "Nano Banana" in CHECK_CONFLICTS_SYSTEM_PROMPT
    assert "gemini-nano-banana-3" in CHECK_CONFLICTS_SYSTEM_PROMPT
    assert "Imagen" not in CHECK_CONFLICTS_SYSTEM_PROMPT

    assert "{ASPECT_RATIO}" in IMAGE_GENERATION_SUFFIX
    assert "{SEED}" in IMAGE_GENERATION_SUFFIX
    assert "{NEGATIVE_PROMPT}" in IMAGE_GENERATION_SUFFIX
    assert "{RESOLUTION}" in INPAINT_SYSTEM_PROMPT
    assert "{ASPECT_RATIO}" in INPAINT_SYSTEM_PROMPT
    assert "realistic teeth texture" in INPAINT_SYSTEM_PROMPT
    assert "{RESOLUTION}" in INPAINT_SUFFIX
    assert "{ASPECT_RATIO}" in INPAINT_SUFFIX
    assert "blurry" in DEFAULT_NEGATIVE_PROMPT
    assert "unnaturally white teeth" in DEFAULT_NEGATIVE_PROMPT
    assert "fused teeth" in DEFAULT_NEGATIVE_PROMPT

    assert "Scene Context & Atmosphere" in PHOTO_INGESTION_SYSTEM_PROMPT
    assert "Camera Optics & Framing" in PHOTO_INGESTION_SYSTEM_PROMPT
    assert "Hyper-Specific Models & Attire" in PHOTO_INGESTION_SYSTEM_PROMPT
    assert "AGE-AGNOSTIC EDITORIAL TERMINOLOGY" in PHOTO_INGESTION_SYSTEM_PROMPT
    assert "Do NOT return JSON" in PHOTO_INGESTION_SYSTEM_PROMPT
    assert "{COMPOSITION_INSTRUCTIONS}" not in WARDROBE_COMPOSITION_SYSTEM_PROMPT
    assert "{COMPOSITION_INSTRUCTIONS}" not in PROP_COMPOSITION_SYSTEM_PROMPT


def test_sanitize_prompt_for_safety_scrubs_minor_and_anatomy_terms() -> None:
    """Verify minor-demographic and raw anatomy terms are scrubbed to safe editorial phrasing."""
    raw_prompt = (
        "Two young boys standing heroically. Left subject, a younger boy with curly hair, "
        "and a taller child on the right. Both little kids and toddlers are watching the teenager."
    )
    sanitized = sanitize_prompt_for_safety(raw_prompt)
    assert "young boy" not in sanitized.lower()
    assert "taller child" not in sanitized.lower()
    assert "little kids" not in sanitized.lower()
    assert "toddler" not in sanitized.lower()
    assert "teenager" not in sanitized.lower()
    assert "Two models" in sanitized
    assert "models" in sanitized

    anatomy_prompt = (
        "Replace Upper torso / chest of Taller child with tank top. "
        "Also replace legs / waist with shorts. The model is bare-headed."
    )
    sanitized_anatomy = sanitize_prompt_for_safety(anatomy_prompt)
    assert "upper torso / chest" not in sanitized_anatomy.lower()
    assert "legs / waist" not in sanitized_anatomy.lower()
    assert "bare-headed" not in sanitized_anatomy.lower()
    assert "Upper garment area" in sanitized_anatomy
    assert "lower garment area" in sanitized_anatomy
    assert "unadorned hair" in sanitized_anatomy


def test_sanitize_prompt_for_safety_preserves_fashion_phrases() -> None:
    """Verify legitimate garment phrases like 'boyfriend jeans' and 'chest pocket' remain intact."""
    fashion_prompt = "Model wearing oversized boyfriend jeans and a linen shirt with a chest pocket."
    sanitized = sanitize_prompt_for_safety(fashion_prompt)
    assert "boyfriend jeans" in sanitized
    assert "chest pocket" in sanitized
