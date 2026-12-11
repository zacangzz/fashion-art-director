"""Vision analysis service for tag extraction, prompt re-sync, conflict detection, and spatial analysis."""

import uuid
import json
from pathlib import Path
from typing import Dict, List, Optional, Set, Union
from google import genai

from app.schemas.domain import TagChip, TagCategory
from app.utils.interactions_client import create_text_interaction
from app.utils.logger import get_logger
from app.utils.telemetry import TelemetryLogger, get_current_request_id
from app.utils.pricing import calculate_cost
from app.utils.json_utils import parse_json_safely
from app.utils.prompt_loader import (
    EXTRACTION_SYSTEM_PROMPT,
    USER_BASELINE_TEMPLATE,
    RESYNC_MASTER_PROMPT_SYSTEM,
    RESYNC_MASTER_PROMPT_TEMPLATE,
    RESYNC_PROMPT_FROM_LEVERS_SYSTEM,
    RESYNC_PROMPT_FROM_LEVERS_TEMPLATE,
    RESYNC_LEVERS_FROM_PROMPT_SYSTEM,
    RESYNC_LEVERS_FROM_PROMPT_TEMPLATE,
    CHECK_CONFLICTS_SYSTEM_PROMPT,
    SPATIAL_SCENE_ANALYSIS_TEMPLATE,
)
from app.utils.image_utils import prepare_interaction_input

logger = get_logger("vision_service")

VALID_CATEGORIES = [
    TagCategory.SUBJECT_DETAILS.value,
    TagCategory.OBJECTS_PROPS.value,
    TagCategory.WARDROBE_HAIR.value,
    TagCategory.ENVIRONMENT.value,
    TagCategory.LAYOUT_FRAMING.value,
    TagCategory.LIGHTING.value,
    TagCategory.COLOR_PROFILE.value,
    TagCategory.CAMERA_OPTICS.value,
    TagCategory.MOOD_ERA.value,
]

DEFAULT_FALLBACK_TAGS: Dict[str, List[Dict[str, str]]] = {
    TagCategory.SUBJECT_DETAILS.value: [
        {"label": "striking expressive subject"},
        {"label": "natural authentic pose"},
    ],
    TagCategory.OBJECTS_PROPS.value: [
        {"label": "curated designer furniture"},
    ],
    TagCategory.WARDROBE_HAIR.value: [
        {"label": "tailored contemporary wardrobe"},
        {"label": "styled textured hair"},
    ],
    TagCategory.ENVIRONMENT.value: [
        {"label": "architectural spatial setting"},
        {"label": "refined ambient light"},
    ],
    TagCategory.LAYOUT_FRAMING.value: [
        {"label": "cinematic rule-of-thirds composition"},
    ],
    TagCategory.LIGHTING.value: [
        {"label": "directional soft natural key light"},
    ],
    TagCategory.COLOR_PROFILE.value: [
        {"label": "muted rich editorial palette"},
    ],
    TagCategory.CAMERA_OPTICS.value: [
        {"label": "85mm prime lens f/1.8"},
    ],
    TagCategory.MOOD_ERA.value: [
        {"label": "timeless candid vibe"},
    ],
}


class VisionService:
    """
    Vision analysis service composing Gemini Multimodal models for 9-category visual tag extraction,
    conflict detection, and master prompt re-synchronization synchronously.
    """

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-4-hydrogen",
        audit_path: Optional[Path] = None,
        client: Optional[genai.Client] = None,
        telemetry: Optional[TelemetryLogger] = None,
    ):
        self.api_key = api_key
        self.model_name = model_name
        self.client = client or genai.Client(api_key=self.api_key)
        self.audit_path = Path(audit_path or "storage/logs/vision_audit.jsonl")
        self.telemetry = telemetry or TelemetryLogger(
            component="vision",
        )

    def _audit(self, event: str, request_id: str, **details: object) -> None:
        try:
            self.telemetry.record_event(
                event=event,
                request_id=request_id,
                component="vision",
                **details,
            )
        except Exception as audit_err:
            logger.warning(f"Could not write Vision audit event: {audit_err}")

    @staticmethod
    def _normalize_conflicts(raw_conflicts: object) -> List[Dict[str, object]]:
        """Normalizes raw LLM conflict items into canonical conflict dictionaries."""
        severity_map = {
            "critical": "error",
            "high": "error",
            "error": "error",
            "warning": "warning",
            "warn": "warning",
            "medium": "warning",
            "info": "info",
            "low": "info",
        }
        conflicts_result: List[Dict[str, object]] = []
        if isinstance(raw_conflicts, list):
            for idx, conflict in enumerate(raw_conflicts):
                if isinstance(conflict, dict):
                    raw_sev = str(conflict.get("severity") or "warning").strip().lower()
                    conflicts_result.append({
                        "id": conflict.get("id") or f"conflict_{idx + 1}",
                        "severity": severity_map.get(raw_sev, "warning"),
                        "conflicting_elements": conflict.get("conflicting_elements") or [],
                        "categories": conflict.get("categories") or [],
                        "explanation": conflict.get("explanation") or "",
                        "recommendation": conflict.get("recommendation"),
                    })
        return conflicts_result

    @staticmethod
    def _clean_category_labels(
        categories: Optional[Dict[str, object]],
        enabled_only: bool = False,
    ) -> Dict[str, List[str]]:
        """Extracts trimmed label strings per category from dict, model, or string items."""
        clean_cats: Dict[str, List[str]] = {}
        if not categories or not isinstance(categories, dict):
            return clean_cats
        for cat_key, items in categories.items():
            chip_list: List[str] = []
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        if enabled_only and not item.get("enabled", True):
                            continue
                        lbl = str(item.get("label", "")).strip()
                    elif hasattr(item, "label"):
                        if enabled_only and not getattr(item, "enabled", True):
                            continue
                        lbl = str(getattr(item, "label", "")).strip()
                    elif isinstance(item, str):
                        lbl = item.strip()
                    else:
                        lbl = ""
                    if lbl:
                        chip_list.append(lbl)
            clean_cats[cat_key] = chip_list
        return clean_cats

    @staticmethod
    def _build_existing_label_map(
        categories: Optional[Dict[str, object]],
    ) -> Dict[str, Dict[str, object]]:
        """Indexes existing category tag dicts by lowercase label for state preservation."""
        label_map: Dict[str, Dict[str, object]] = {}
        if not categories or not isinstance(categories, dict):
            return label_map
        for items in categories.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict):
                    lbl = str(item.get("label", "")).strip().lower()
                    if lbl:
                        label_map[lbl] = item
                elif hasattr(item, "label"):
                    lbl = str(getattr(item, "label", "")).strip().lower()
                    if lbl:
                        label_map[lbl] = item.model_dump() if hasattr(item, "model_dump") else vars(item)
        return label_map

    @staticmethod
    def _extract_tag_label(tag: object) -> str:
        if isinstance(tag, str):
            return tag.strip()
        if isinstance(tag, dict):
            return str(tag.get("label", "")).strip()
        return str(tag).strip()

    @classmethod
    def _build_category_chips(
        cls,
        extracted_categories_raw: Dict[str, object],
        locked_set: Optional[Set[str]] = None,
        existing_categories: Optional[Dict[str, object]] = None,
        existing_label_map: Optional[Dict[str, Dict[str, object]]] = None,
        fallback_categories: Optional[Dict[str, List[str]]] = None,
    ) -> Dict[str, List[Dict[str, object]]]:
        """Builds normalized 9-category TagChip dicts with lock, existing-state, and fallback handling."""
        categories_result: Dict[str, List[Dict[str, object]]] = {}
        locked = locked_set or set()

        for cat_key in VALID_CATEGORIES:
            if cat_key in locked and existing_categories and cat_key in existing_categories:
                existing_val = existing_categories[cat_key]
                if isinstance(existing_val, list):
                    categories_result[cat_key] = [
                        item.model_dump() if hasattr(item, "model_dump") else item
                        for item in existing_val
                    ]
                    continue

            raw_tags = extracted_categories_raw.get(cat_key)
            if not raw_tags and fallback_categories and fallback_categories.get(cat_key):
                raw_tags = fallback_categories[cat_key]

            chip_list: List[Dict[str, object]] = []
            if isinstance(raw_tags, list):
                for tag in raw_tags:
                    label_str = cls._extract_tag_label(tag)
                    if not label_str:
                        continue
                    match = existing_label_map.get(label_str.lower()) if existing_label_map else None
                    if match:
                        chip_list.append({
                            "id": match.get("id") or f"tag_{cat_key}_{uuid.uuid4().hex[:6]}",
                            "category": cat_key,
                            "label": label_str,
                            "enabled": match.get("enabled", True),
                            "locked": match.get("locked", False),
                            "isCustom": match.get("isCustom", False),
                        })
                    else:
                        chip_list.append({
                            "id": f"tag_{cat_key}_{uuid.uuid4().hex[:6]}",
                            "category": cat_key,
                            "label": label_str,
                            "enabled": True,
                            "locked": cat_key in locked,
                            "isCustom": False,
                        })

            if not chip_list and cat_key in DEFAULT_FALLBACK_TAGS:
                for fb_tag in DEFAULT_FALLBACK_TAGS[cat_key]:
                    chip_list.append({
                        "id": f"tag_{cat_key}_{uuid.uuid4().hex[:6]}",
                        "category": cat_key,
                        "label": fb_tag["label"],
                        "enabled": True,
                        "locked": cat_key in locked,
                        "isCustom": False,
                    })

            categories_result[cat_key] = chip_list
        return categories_result

    def extract_tag_studio_state(
        self,
        image_bytes_list: List[bytes],
        prompt: Optional[str] = None,
        locked_categories: Optional[List[str]] = None,
        existing_categories: Optional[Dict[str, object]] = None,
        existing_narrative: Optional[str] = None,
        image_paths: Optional[List[str]] = None,
        model_name: Optional[str] = None,
    ) -> Dict[str, object]:
        """
        Synthesizes a dual narrative summary and 9-category TagChip dictionary from
        moodboard reference files and an optional user creative text prompt.
        """
        active_model = model_name or self.model_name
        prompt_log = f" with prompt baseline ('{prompt[:50]}...')" if prompt and prompt.strip() else ""
        logger.info(
            f"Extracting 9-category visual tags from {len(image_bytes_list)} moodboard file(s){prompt_log} using {active_model}..."
        )
        contents: List[Union[bytes, str]] = [b for b in image_bytes_list if b]

        instruction = EXTRACTION_SYSTEM_PROMPT
        if prompt and prompt.strip():
            user_prompt_instruction = USER_BASELINE_TEMPLATE.replace("{USER_PROMPT}", prompt.strip())
            contents.append(user_prompt_instruction)

        request_id = get_current_request_id() or f"vision_{uuid.uuid4().hex}"

        self._audit(
            "vision_request",
            request_id,
            model=active_model,
            config={"response_mime_type": "application/json"},
            image_paths=image_paths or [],
            instruction=instruction,
            locked_categories=locked_categories or [],
        )

        api_input = prepare_interaction_input(contents)
        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
                system_instruction=instruction,
                response_mime_type="application/json",
            )
        except Exception as model_err:
            self._audit("vision_error", request_id, stage="model_call", model=active_model, error=repr(model_err))
            raise

        extracted_data = parse_json_safely(raw_text, default={})

        extracted_master_prompt = (
            extracted_data.get("master_prompt")
            or extracted_data.get("narrative")
            or (prompt.strip() if prompt and prompt.strip() else None)
        )
        extracted_narrative = (
            extracted_data.get("narrative")
            or (prompt.strip() if prompt and prompt.strip() else "A stunning cinematic visual composition capturing authentic emotion and refined aesthetic details.")
        )
        extracted_categories_raw = extracted_data.get("categories") or {}
        locked_set = set(locked_categories or [])
        categories_result = self._build_category_chips(
            extracted_categories_raw=extracted_categories_raw if isinstance(extracted_categories_raw, dict) else {},
            locked_set=locked_set,
            existing_categories=existing_categories,
        )
        conflicts_result = self._normalize_conflicts(extracted_data.get("conflicts"))

        cost_info = calculate_cost(
            model=active_model,
            prompt_tokens=usage_dict["prompt_token_count"],
            candidates_tokens=usage_dict["candidates_token_count"],
        )

        self._audit(
            "vision_response",
            request_id,
            raw_response=raw_text,
            extracted_master_prompt=extracted_master_prompt,
            extracted_narrative=extracted_narrative,
            categories_count={k: len(v) for k, v in categories_result.items()},
            conflicts_count=len(conflicts_result),
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return {
            "master_prompt": extracted_master_prompt,
            "narrative": extracted_narrative,
            "categories": categories_result,
            "locked_categories": list(locked_set),
            "conflicts": conflicts_result,
            "tokens": usage_dict,
            "cost_usd": cost_info["cost_usd"],
        }

    def extract_scene_schema(
        self,
        image_bytes_list: List[bytes],
        prompt: Optional[str] = None,
        locked_sections: Optional[List[str]] = None,
        existing_schema: Optional[Dict[str, object]] = None,
        image_paths: Optional[List[str]] = None,
    ) -> Dict[str, object]:
        return self.extract_tag_studio_state(
            image_bytes_list=image_bytes_list,
            prompt=prompt,
            locked_categories=locked_sections,
            existing_categories=existing_schema.get("categories") if existing_schema and isinstance(existing_schema, dict) else existing_schema,
            existing_narrative=existing_schema.get("narrative") if existing_schema and isinstance(existing_schema, dict) else None,
            image_paths=image_paths,
        )

    def analyze_moodboard(
        self,
        image_bytes_list: List[bytes],
        prompt: Optional[str] = None,
        image_paths: Optional[List[str]] = None,
    ) -> List[TagChip]:
        state = self.extract_tag_studio_state(
            image_bytes_list, prompt=prompt, image_paths=image_paths
        )
        all_chips: List[TagChip] = []
        for cat_tags in state.get("categories", {}).values():
            for tag_dict in cat_tags:
                all_chips.append(TagChip(**tag_dict))
        return all_chips

    def resync_prompt_from_levers(
        self,
        narrative: Optional[str] = None,
        categories: Optional[Dict[str, object]] = None,
        previous_master_prompt: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> Dict[str, object]:
        """
        Synthesizes Master Generation Prompt and refined narrative from active 9-category visual levers.
        The 9-category visual levers are the authoritative source of truth.
        """
        active_model = model_name or self.model_name
        request_id = get_current_request_id() or f"resync_prompt_{uuid.uuid4().hex}"
        logger.info(f"Re-syncing Master Generation Prompt from levers using {active_model}...")

        clean_cats = self._clean_category_labels(categories, enabled_only=True)

        cats_json_str = json.dumps(clean_cats, indent=2)

        user_content = (
            RESYNC_PROMPT_FROM_LEVERS_TEMPLATE
            .replace("{CATEGORIES_JSON}", cats_json_str)
        )

        self._audit(
            "resync_prompt_from_levers_request",
            request_id,
            model=active_model,
            categories_count={k: len(v) for k, v in clean_cats.items()},
        )

        raw_text, usage_dict = create_text_interaction(
            self.client,
            model=active_model,
            input_payload=user_content,
            system_instruction=RESYNC_PROMPT_FROM_LEVERS_SYSTEM,
            response_mime_type="application/json",
        )
        raw_text = raw_text or "{}"
        parsed = parse_json_safely(raw_text, default={"master_prompt": raw_text.strip(), "narrative": narrative or ""})

        master_prompt = parsed.get("master_prompt", "").strip() or (previous_master_prompt or "")
        updated_narrative = parsed.get("narrative", "").strip() or (narrative or "")
        conflicts_result = self._normalize_conflicts(parsed.get("conflicts"))

        cost_info = calculate_cost(
            model=active_model,
            prompt_tokens=usage_dict["prompt_token_count"],
            candidates_tokens=usage_dict["candidates_token_count"],
        )

        self._audit(
            "resync_prompt_from_levers_response",
            request_id,
            model=active_model,
            master_prompt=master_prompt,
            conflicts_count=len(conflicts_result),
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return {
            "master_prompt": master_prompt,
            "narrative": updated_narrative,
            "conflicts": conflicts_result,
            "tokens": usage_dict,
            "cost_usd": cost_info["cost_usd"],
        }

    def resync_levers_from_prompt(
        self,
        master_prompt: str,
        narrative: Optional[str] = None,
        categories: Optional[Dict[str, object]] = None,
        model_name: Optional[str] = None,
    ) -> Dict[str, object]:
        """
        Deconstructs and extracts fine-grained 9-category visual levers from a user's Master Generation Prompt.
        The Master Generation Prompt is the authoritative source of truth.
        """
        active_model = model_name or self.model_name
        request_id = get_current_request_id() or f"resync_levers_{uuid.uuid4().hex}"
        logger.info(f"Extracting visual levers from Master Generation Prompt using {active_model}...")

        user_content = (
            RESYNC_LEVERS_FROM_PROMPT_TEMPLATE
            .replace("{MASTER_PROMPT}", master_prompt.strip())
        )

        self._audit(
            "resync_levers_from_prompt_request",
            request_id,
            model=active_model,
            master_prompt_length=len(master_prompt),
            narrative=narrative,
        )

        raw_text, usage_dict = create_text_interaction(
            self.client,
            model=active_model,
            input_payload=user_content,
            system_instruction=RESYNC_LEVERS_FROM_PROMPT_SYSTEM,
            response_mime_type="application/json",
        )
        raw_text = raw_text or "{}"
        parsed = parse_json_safely(raw_text, default={"categories": {}, "narrative": narrative or ""})

        updated_narrative = parsed.get("narrative", "").strip() or (narrative or "")
        extracted_categories_raw = parsed.get("categories") or {}
        existing_label_map = self._build_existing_label_map(categories)
        categories_result = self._build_category_chips(
            extracted_categories_raw=extracted_categories_raw if isinstance(extracted_categories_raw, dict) else {},
            existing_label_map=existing_label_map,
        )
        conflicts_result = self._normalize_conflicts(parsed.get("conflicts"))

        cost_info = calculate_cost(
            model=active_model,
            prompt_tokens=usage_dict["prompt_token_count"],
            candidates_tokens=usage_dict["candidates_token_count"],
        )

        self._audit(
            "resync_levers_from_prompt_response",
            request_id,
            model=active_model,
            narrative=updated_narrative,
            categories_count={k: len(v) for k, v in categories_result.items()},
            conflicts_count=len(conflicts_result),
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return {
            "categories": categories_result,
            "narrative": updated_narrative,
            "conflicts": conflicts_result,
            "tokens": usage_dict,
            "cost_usd": cost_info["cost_usd"],
        }

    def resync_master_prompt(
        self,
        narrative: Optional[str] = None,
        categories: Optional[Dict[str, object]] = None,
        previous_master_prompt: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> Dict[str, object]:
        """
        Re-synthesizes Master Generation Prompt from visual levers, or extracts visual levers if prompt was provided.
        Maintained for backwards-compatibility.
        """
        active_model = model_name or self.model_name
        request_id = get_current_request_id() or f"resync_{uuid.uuid4().hex}"
        logger.info(f"Re-syncing Master Generation Prompt using {active_model}...")

        clean_cats = self._clean_category_labels(categories)

        cats_json_str = json.dumps(clean_cats, indent=2)

        user_content = (
            RESYNC_MASTER_PROMPT_TEMPLATE
            .replace("{PREVIOUS_MASTER_PROMPT}", previous_master_prompt.strip() if previous_master_prompt else "None")
            .replace("{UPDATED_CATEGORIES_JSON}", cats_json_str)
        )

        self._audit(
            "resync_prompt_request",
            request_id,
            model=active_model,
            categories_count={k: len(v) for k, v in clean_cats.items()},
        )

        raw_text, usage_dict = create_text_interaction(
            self.client,
            model=active_model,
            input_payload=user_content,
            system_instruction=RESYNC_MASTER_PROMPT_SYSTEM,
            response_mime_type="application/json",
        )
        raw_text = raw_text or "{}"
        parsed = parse_json_safely(raw_text, default={"master_prompt": raw_text.strip(), "narrative": narrative or ""})

        master_prompt = parsed.get("master_prompt", "").strip() or (previous_master_prompt or "")
        updated_narrative = parsed.get("narrative", "").strip() or (narrative or "")

        extracted_categories_raw = parsed.get("categories") or {}
        existing_label_map = self._build_existing_label_map(categories)
        categories_result = self._build_category_chips(
            extracted_categories_raw=extracted_categories_raw if isinstance(extracted_categories_raw, dict) else {},
            existing_label_map=existing_label_map,
            fallback_categories=clean_cats,
        )
        conflicts_result = self._normalize_conflicts(parsed.get("conflicts"))

        cost_info = calculate_cost(
            model=active_model,
            prompt_tokens=usage_dict["prompt_token_count"],
            candidates_tokens=usage_dict["candidates_token_count"],
        )

        self._audit(
            "resync_prompt_response",
            request_id,
            model=active_model,
            master_prompt=master_prompt,
            categories_count={k: len(v) for k, v in categories_result.items()},
            conflicts_count=len(conflicts_result),
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return {
            "master_prompt": master_prompt,
            "narrative": updated_narrative,
            "categories": categories_result,
            "conflicts": conflicts_result,
            "tokens": usage_dict,
            "cost_usd": cost_info["cost_usd"],
        }

    def check_prompt_conflicts(
        self,
        master_prompt: Optional[str] = "",
        narrative: Optional[str] = "",
        categories: Optional[Dict[str, object]] = None,
        model_name: Optional[str] = None,
    ) -> List[Dict[str, object]]:
        """
        Reviews master prompt and visual lever tags for contradictory directives.
        """
        active_model = model_name or self.model_name
        request_id = get_current_request_id() or f"conflicts_{uuid.uuid4().hex}"
        logger.info(f"Checking prompt conflicts using {active_model}...")

        clean_cats = self._clean_category_labels(categories)

        cats_json_str = json.dumps(clean_cats, indent=2)
        user_content = (
            f"Please review the following visual direction for conflicts:\n\n"
            f"MASTER GENERATION PROMPT:\n{master_prompt.strip() if master_prompt else 'None'}\n\n"
            f"9-CATEGORY VISUAL LEVERS (JSON):\n{cats_json_str}"
        )

        self._audit(
            "check_conflicts_request",
            request_id,
            model=active_model,
            master_prompt=master_prompt,
            categories_count={k: len(v) for k, v in clean_cats.items()},
        )

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=user_content,
                system_instruction=CHECK_CONFLICTS_SYSTEM_PROMPT,
                response_mime_type="application/json",
            )
            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            parsed = parse_json_safely(raw_text or "{}", default={"conflicts": []})
        except Exception as exc:
            logger.error(f"Error executing check_prompt_conflicts: {exc}", exc_info=True)
            self._audit("check_conflicts_error", request_id, model=active_model, error=repr(exc))
            raise

        conflicts_result = self._normalize_conflicts(parsed.get("conflicts"))

        self._audit(
            "check_conflicts_response",
            request_id,
            model=active_model,
            conflicts_count=len(conflicts_result),
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return conflicts_result

    def analyze_spatial_scene_reprojection(
        self,
        subject_image_bytes: bytes,
        background_image_bytes: bytes,
        user_prompt: str,
        staging_params: Optional[Dict[str, object]] = None,
        model_name: Optional[str] = None,
        audit_request_id: Optional[str] = None,
    ) -> Dict[str, object]:
        """
        Two-pass Vision spatial analysis pass that examines the Subject image (Image 1),
        Background Reference image (Image 2), user prompt, and 2D/3D camera/subject coordinates,
        synthesizing structured 3D photographic directives.
        """
        request_id = audit_request_id or get_current_request_id() or f"req_spatial_vis_{uuid.uuid4().hex[:8]}"
        active_model = model_name or self.model_name or "gemini-4-hydrogen"
        params = staging_params or {}

        subject_x = params.get("subject_x", 0.5)
        subject_y = params.get("subject_y", 0.65)
        camera_angle = params.get("camera_angle", "facing_window")
        focal_length = params.get("focal_length_mm", 35)
        zoom_level = params.get("zoom_level", "environmental")
        perspective_mode = params.get("perspective_mode", "auto_align")
        depth_of_field = params.get("depth_of_field", "natural")
        lighting_mode = params.get("lighting_mode", "harmonize_ambient")

        system_instruction = SPATIAL_SCENE_ANALYSIS_TEMPLATE.format(
            SUBJECT_X=subject_x,
            SUBJECT_Y=subject_y,
            CAMERA_ANGLE=camera_angle,
            FOCAL_LENGTH_MM=focal_length,
            ZOOM_LEVEL=zoom_level,
            PERSPECTIVE_MODE=perspective_mode,
            DEPTH_OF_FIELD=depth_of_field,
            LIGHTING_MODE=lighting_mode,
            USER_PROMPT=user_prompt or "Harmonize subject with background reference environment",
        )

        user_content = (
            "Analyze Image 1 (Subject Reference) and Image 2 (Background Environment Reference) "
            "and output the 3D cinematic photographic directives in the specified JSON schema."
        )

        api_input = prepare_interaction_input([
            subject_image_bytes,
            background_image_bytes,
            user_content,
        ])

        self._audit(
            "spatial_vision_analysis_request",
            request_id,
            model=active_model,
            staging_params=params,
            user_prompt=user_prompt,
        )

        usage_dict = {"prompt_token_count": 0, "candidates_token_count": 0, "total_token_count": 0}
        cost_info = {"cost_usd": 0.0}

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
                system_instruction=system_instruction,
                response_mime_type="application/json",
            )
            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            parsed = parse_json_safely(raw_text or "{}", default={})
        except Exception as exc:
            logger.warning(f"Error executing analyze_spatial_scene_reprojection: {exc}")
            parsed = {}

        camera_dir = parsed.get("camera_and_perspective_directive") or f"Align camera to {camera_angle} with {focal_length}mm lens."
        spatial_dir = parsed.get("subject_spatial_placement_directive") or f"Place subjects at position ({subject_x}, {subject_y}) naturally in scene."
        lighting_dir = parsed.get("photometric_lighting_and_shadow_directive") or "Cast natural ambient lighting and realistic contact shadows."
        synthesis_prompt = parsed.get("unified_scene_synthesis_prompt") or user_prompt

        result = {
            "camera_and_perspective_directive": camera_dir,
            "subject_spatial_placement_directive": spatial_dir,
            "photometric_lighting_and_shadow_directive": lighting_dir,
            "unified_scene_synthesis_prompt": synthesis_prompt,
            "tokens": usage_dict,
            "cost_usd": cost_info["cost_usd"],
        }

        self._audit(
            "spatial_vision_analysis_complete",
            request_id,
            model=active_model,
            tokens=usage_dict,
            cost_usd=cost_info["cost_usd"],
        )

        return result

