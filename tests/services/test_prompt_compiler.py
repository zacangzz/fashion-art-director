"""PromptCompiler narrative, delta, inpaint, background, and spatial prompt tests.

Reading order:
1. Modular narrative compilation and delta prompt adjustment tests.
2. Color constancy lock and custom tag preservation tests.
3. Background harmonization and 3D spatial directive tests.
"""

from app.services.prompt_compiler import (
    PromptCompiler,
    compile_delta_prompt,
    compile_prompt,
)


def test_compile_prompt_modular_narrative() -> None:
    """Verify `compile_prompt` assembles all 9 category groups into structured prose."""
    narrative = "A stunning cinematic visual of a child on a patio."
    categories = {
        "subject_details": [{"label": "young boy with ginger hair", "weight": 1.0, "enabled": True}],
        "wardrobe_hair": [{"label": "cream knit sweater", "weight": 1.0, "enabled": True}],
        "environment": [{"label": "sunlit stone terrace", "weight": 1.0, "enabled": True}],
        "objects_props": [{"label": "terracotta outdoor sofa", "weight": 1.0, "enabled": True}],
        "layout_framing": [{"label": "medium-wide shot", "weight": 1.0, "enabled": True}],
        "camera_optics": [{"label": "35mm prime lens", "weight": 1.5, "enabled": True}],
        "lighting": [{"label": "golden hour sunlight", "weight": 1.0, "enabled": True}],
        "color_profile": [{"label": "warm earthy palette", "weight": 1.0, "enabled": True}],
        "mood_era": [{"label": "1970s retro luxury", "weight": 1.0, "enabled": True}],
    }

    compiled = compile_prompt(narrative=narrative, categories=categories)
    assert "A stunning cinematic visual of a child on a patio." in compiled
    assert "Subject: young boy with ginger hair, wearing cream knit sweater." in compiled
    assert "Environment: set in sunlit stone terrace, featuring terracotta outdoor sofa." in compiled
    assert "Composition: medium-wide shot, shot on 35mm prime lens." in compiled
    assert "Lighting & Color: illuminated with golden hour sunlight, color palette of warm earthy palette." in compiled
    assert "Aesthetic: 1970s retro luxury." in compiled


def test_compile_delta_prompt_preservation_and_adjustments() -> None:
    """Verify `compile_delta_prompt` isolates changed categories against locked baselines."""
    baseline_categories = {
        "subject_details": [{"label": "young boy with ginger hair", "weight": 1.0, "enabled": True}],
        "wardrobe_hair": [{"label": "cream knit sweater", "weight": 1.0, "enabled": True}],
        "environment": [{"label": "sunlit stone terrace", "weight": 1.0, "enabled": True}],
        "lighting": [{"label": "golden hour sunlight", "weight": 1.0, "enabled": True}],
    }
    current_categories = {
        "subject_details": [{"label": "young boy with ginger hair", "weight": 1.0, "enabled": True}],
        "wardrobe_hair": [{"label": "navy blue pea coat", "weight": 1.0, "enabled": True}],
        "environment": [{"label": "sunlit stone terrace", "weight": 1.0, "enabled": True}],
        "lighting": [{"label": "golden hour sunlight", "weight": 1.0, "enabled": True}],
    }

    delta_prompt = compile_delta_prompt(
        narrative="Child on the terrace with a darker jacket.",
        categories=current_categories,
        baseline_narrative="Child on the terrace in sweater.",
        baseline_categories=baseline_categories,
        locked_categories=["subject_details", "environment"],
    )

    assert "Visual Reference Foundation" in delta_prompt
    assert "Requested Modifications" in delta_prompt
    assert "navy blue pea coat" in delta_prompt


def test_compile_delta_prompt_color_constancy_lock() -> None:
    """Verify delta prompts inject the color constancy and white-balance lock clause."""
    baseline_categories = {
        "wardrobe_hair": [{"label": "white cotton t-shirt", "weight": 1.0, "enabled": True}],
    }
    current_categories = {
        "wardrobe_hair": [{"label": "charcoal wool coat", "weight": 1.0, "enabled": True}],
    }
    delta_prompt = compile_delta_prompt(
        narrative="Updated outerwear.",
        categories=current_categories,
        baseline_narrative="Original baseline.",
        baseline_categories=baseline_categories,
    )
    assert "Color Constancy & Calibrated White Balance Lock" in delta_prompt
    assert "Kelvin color temperature" in delta_prompt
    assert "color bounce" not in delta_prompt


def test_compile_delta_prompt_preserves_custom_tags() -> None:
    """Verify `compile_delta_prompt` appends custom user tags."""
    compiled = PromptCompiler.compile_delta_prompt(
        narrative="Same editorial portrait",
        categories={"subject_details": ["tailored wool coat"]},
        baseline_narrative="Same editorial portrait",
        baseline_categories={"subject_details": ["tailored wool coat"]},
        custom_tags=["anamorphic lens flare", "velvet collar"],
    )
    assert "anamorphic lens flare" in compiled
    assert "velvet collar" in compiled


def test_inpaint_prompt_color_constancy_lock() -> None:
    """Verify inpaint prompts include the white-balance and color-constancy lock."""
    mask_stats = {
        "coverage_percentage": 10.5,
        "bounding_box": {"min_x": 50, "min_y": 50, "max_x": 150, "max_y": 150},
        "normalized_bounding_box": {"min_x": 0.25, "min_y": 0.25, "max_x": 0.75, "max_y": 0.75},
        "centroid": {"x": 100, "y": 100, "norm_x": 0.5, "norm_y": 0.5},
    }
    inpaint_prompt = PromptCompiler.format_inpaint_prompt(
        prompt="Swap leather bag for canvas tote",
        mask_stats=mask_stats,
        aspect_ratio="2:3",
    )
    assert "Color Constancy & White Balance Lock" in inpaint_prompt
    assert "Kelvin color temperature" in inpaint_prompt


def test_prompt_compiler_background_harmonization() -> None:
    """Verify background refinement prompts reflect perspective, DoF, and lighting modes."""
    prompt = "Place model standing next to concrete wall"

    compiled_auto = PromptCompiler.format_background_refinement_prompt(
        prompt=prompt,
        perspective_mode="auto_align",
        depth_of_field="cinematic_bokeh",
        lighting_mode="harmonize_ambient",
    )
    assert "MASTER PHOTOGRAPHIC SCENE SYNTHESIS" in compiled_auto
    assert "horizon" in compiled_auto.lower() or "perspective" in compiled_auto.lower()
    assert "bokeh" in compiled_auto.lower() or "f/1.4" in compiled_auto
    assert "ambient light spill" in compiled_auto.lower()
    assert prompt in compiled_auto

    compiled_preserve = PromptCompiler.format_background_refinement_prompt(
        prompt=prompt,
        perspective_mode="preserve_bg",
        depth_of_field="crisp_architectural",
        lighting_mode="match_white_balance",
    )
    assert "perspective geometry" in compiled_preserve.lower()
    assert "architectural clarity" in compiled_preserve.lower()
    assert "neutral white balance" in compiled_preserve.lower()


def test_prompt_compiler_spatial_directives() -> None:
    """Verify spatial placement, camera, and lighting directives embed into synthesis prompt."""
    compiled = PromptCompiler.format_background_refinement_prompt(
        prompt="two brothers standing by the window",
        perspective_mode="auto_align",
        depth_of_field="cinematic_bokeh",
        lighting_mode="harmonize_ambient",
        spatial_placement_instruction="Position brothers at (0.5, 0.65) in front of window midground.",
        camera_directive="Camera at 28mm wide angle facing window.",
        lighting_directive="Soft ambient backlight with rim illumination.",
    )

    assert "MASTER PHOTOGRAPHIC SCENE SYNTHESIS" in compiled
    assert "Camera at 28mm wide angle facing window." in compiled
    assert "Position brothers at (0.5, 0.65) in front of window midground." in compiled
    assert "Soft ambient backlight with rim illumination." in compiled
    assert "NO 2D sticker cutouts" in compiled
