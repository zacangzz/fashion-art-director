"""Synchronous service for wardrobe segmentation, feature extraction, subject grounding, and upscaling."""

import os
import io
import uuid
import time
import concurrent.futures
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from PIL import Image
from google import genai

from app.db.database import FirestoreManager
from app.services.storage_service import StorageService
from app.services.image_generator import ImageGenerator
from app.schemas.domain import (
    WardrobeSegmentationResult,
    ClothingRegionDetectionResult,
    GarmentExtractedDetails,
)
from app.utils.image_signing import build_signed_image_url
from app.utils.interactions_client import create_text_interaction
from app.utils.logger import get_logger
from app.utils.telemetry import TelemetryLogger
from app.utils.pricing import calculate_cost
from app.utils.json_utils import parse_json_safely
from app.utils.image_utils import (
    prepare_interaction_input,
    normalize_bounding_box,
    standardize_image_to_srgb,
)
from app.utils.prompt_loader import (
    WARDROBE_SEGMENTATION_PROMPT,
    CLOTHING_REGION_DETECTION_PROMPT,
    SUBJECT_GROUNDING_PROMPT,
    GARMENT_UPSCALE_SYSTEM_PROMPT,
    GARMENT_FEATURE_EXTRACTION_PROMPT,
    PHOTO_INGESTION_SYSTEM_PROMPT,
    sanitize_prompt_for_safety,
)

logger = get_logger("wardrobe_service")


class WardrobeService:
    """
    Synchronous service responsible for wardrobe management: lookbook segmentation, feature extraction,
    spatial subject grounding, and garment upscale processing.
    Composes ImageGenerator, StorageService, FirestoreManager, and TelemetryLogger.
    Zero circular coupling.
    """

    def __init__(
        self,
        db_manager: FirestoreManager,
        api_key: str,
        storage_dir: Optional[str] = None,
        storage_service: Optional[StorageService] = None,
        vision_model: str = "gemini-4-hydrogen",
        imagen_model: str = "gemini-nano-banana-3",
        audit_path: Optional[str] = None,
        client: Optional[genai.Client] = None,
        image_generator: Optional[ImageGenerator] = None,
        telemetry: Optional[TelemetryLogger] = None,
        generation_service: Optional[object] = None,
    ):
        self.db = db_manager
        self.db_manager = db_manager
        self.api_key = api_key
        self.storage_dir = storage_dir or "./storage"
        self.storage_service = storage_service or StorageService(storage_dir=self.storage_dir, environment="local")
        self.vision_model = vision_model
        self.imagen_model = imagen_model
        self.audit_path = audit_path
        self.client = client or genai.Client(api_key=api_key)
        self.image_generator = image_generator
        self.telemetry = telemetry or TelemetryLogger(
            component="wardrobe",
        )

    def _audit(self, event_type: str, request_id: str, **kwargs: object) -> None:
        try:
            self.telemetry.record_event(
                event=event_type,
                request_id=request_id,
                component="wardrobe",
                **kwargs,
            )
        except Exception as e:
            logger.warning(f"Failed to write wardrobe audit log: {e}")

    def _normalize_bbox(self, bbox_raw: object, img_w: int, img_h: int) -> Optional[List[float]]:
        return normalize_bounding_box(bbox_raw, img_w, img_h)

    def extract_garment_features(
        self,
        crop_bytes: bytes,
        label: str,
        category: str,
        vision_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        active_model = vision_model or self.vision_model
        request_id = f"feat_{uuid.uuid4().hex[:8]}"
        api_input = prepare_interaction_input([
            crop_bytes,
            f"GARMENT TARGET: {label} ({category})\n" + GARMENT_FEATURE_EXTRACTION_PROMPT,
        ])

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
                response_mime_type="application/json",
                response_schema=GarmentExtractedDetails,
            )
            parsed = parse_json_safely(raw_text, default={})
            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            feat_cost = float(cost_info.get("cost_usd", 0.0))
            feat_tokens = int(usage_dict.get("total_token_count", 0))

            if isinstance(parsed, dict):
                parsed["_cost_usd"] = feat_cost
                parsed["_tokens"] = feat_tokens

            self._audit(
                "garment_feature_extraction_success",
                request_id,
                label=label,
                category=category,
                has_text=parsed.get("has_text_or_logo", False) if isinstance(parsed, dict) else False,
                has_graphic=parsed.get("has_graphic_or_print", False) if isinstance(parsed, dict) else False,
                tokens=feat_tokens,
                cost_usd=feat_cost,
            )
            return parsed if isinstance(parsed, dict) else {}
        except Exception as exc:
            logger.warning(f"Feature extraction failed for '{label}': {exc}")
            return {
                "garment_type": label,
                "primary_color": "as shown",
                "fabric_texture": "standard fabric",
                "has_graphic_or_print": False,
                "has_text_or_logo": False,
                "exact_text_content": [],
                "graphic_description": None,
                "logo_and_print_placement": None,
                "hardware_and_details": None,
                "_cost_usd": 0.0,
                "_tokens": 0,
            }

    def segment_and_save_sheet(
        self,
        image_bytes: bytes,
        original_filename: str = "wardrobe_sheet.png",
        vision_model: Optional[str] = None,
        user_id: str = "local_dev_user",
    ) -> List[Dict[str, Any]]:
        active_model = vision_model or self.vision_model
        sheet_id = f"sheet_{uuid.uuid4().hex[:8]}"
        request_id = f"seg_{uuid.uuid4().hex}"
        logger.info(f"Segmenting wardrobe sheet {sheet_id} ({len(image_bytes)} bytes) using vision model '{active_model}' for user '{user_id}'")

        safe_ext = os.path.splitext(original_filename)[1] or ".png"
        source_filename = f"{sheet_id}_source{safe_ext}"
        source_storage_path = self.storage_service.upload_bytes(
            user_id=user_id,
            category="wardrobe/sources",
            filename=source_filename,
            data=image_bytes,
        )

        api_input = prepare_interaction_input([image_bytes, WARDROBE_SEGMENTATION_PROMPT])

        self._audit(
            "wardrobe_segmentation_requested",
            request_id,
            sheet_id=sheet_id,
            vision_model=active_model,
            image_bytes_len=len(image_bytes),
        )

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
                response_mime_type="application/json",
                response_schema=WardrobeSegmentationResult,
            )
            parsed = parse_json_safely(raw_text, default={})
            items_raw = parsed.get("items", []) if isinstance(parsed, dict) else []

            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            seg_cost = float(cost_info.get("cost_usd", 0.0))
            seg_tokens = int(usage_dict.get("total_token_count", 0))

            self._audit(
                "wardrobe_segmentation_success",
                request_id,
                sheet_id=sheet_id,
                items_detected=len(items_raw),
                tokens=seg_tokens,
                cost_usd=seg_cost,
            )
        except Exception as e:
            self._audit("wardrobe_segmentation_error", request_id, sheet_id=sheet_id, error=str(e))
            logger.error(f"Wardrobe segmentation failed: {e}")
            raise

        # Load PIL image for cropping
        pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img_w, img_h = pil_img.size

        results: List[Dict[str, Any]] = []
        cost_per_item = seg_cost / max(len(items_raw), 1)
        tokens_per_item = seg_tokens // max(len(items_raw), 1)

        def _process_item(item_data: Dict[str, Any]) -> Dict[str, Any]:
            item_id = f"item_{uuid.uuid4().hex[:8]}"
            label = item_data.get("label", "Garment Item")
            category = item_data.get("category", "tops")
            bbox_raw = item_data.get("bounding_box", {})

            norm_box = self._normalize_bbox(bbox_raw, img_w, img_h)
            if not norm_box:
                norm_box = [0.0, 0.0, 1.0, 1.0]

            ymin, xmin, ymax, xmax = norm_box
            pad_y = (ymax - ymin) * 0.025
            pad_x = (xmax - xmin) * 0.025
            crop_ymin = max(0.0, ymin - pad_y)
            crop_xmin = max(0.0, xmin - pad_x)
            crop_ymax = min(1.0, ymax + pad_y)
            crop_xmax = min(1.0, xmax + pad_x)

            left = max(0, int(crop_xmin * img_w))
            top = max(0, int(crop_ymin * img_h))
            right = min(img_w, int(crop_xmax * img_w))
            bottom = min(img_h, int(crop_ymax * img_h))

            if right <= left or bottom <= top:
                left, top, right, bottom = 0, 0, img_w, img_h

            cropped_pil = pil_img.crop((left, top, right, bottom))
            crop_buf = io.BytesIO()
            cropped_pil.save(crop_buf, format="PNG")
            crop_bytes = standardize_image_to_srgb(crop_buf.getvalue(), target_format="PNG")

            crop_filename = f"{item_id}_cropped.png"
            crop_storage_path = self.storage_service.upload_bytes(
                user_id=user_id,
                category="wardrobe/items",
                filename=crop_filename,
                data=crop_bytes,
            )

            # Extract detailed features
            details = self.extract_garment_features(
                crop_bytes, label, category, vision_model=active_model
            )
            feat_cost = float(details.pop("_cost_usd", 0.0))
            feat_tokens = int(details.pop("_tokens", 0))

            total_item_cost = round(cost_per_item + feat_cost, 6)
            total_item_tokens = tokens_per_item + feat_tokens

            db_payload = {
                "id": item_id,
                "source_image_path": source_storage_path,
                "label": label,
                "category": category,
                "cropped_image_path": crop_storage_path,
                "upscaled_image_path": None,
                "upscale_status": "pending",
                "bbox_json": norm_box,
                "extracted_details_json": details,
                "cost_usd": total_item_cost,
                "tokens": total_item_tokens,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }

            created = self.db.create_wardrobe_item(user_id=user_id, item_data=db_payload)

            res_item = dict(created)
            res_item["bbox"] = norm_box
            res_item["extracted_details"] = details
            if not res_item.get("image_url"):
                res_item["image_url"] = build_signed_image_url(crop_storage_path)
            if not res_item.get("source_image_url"):
                res_item["source_image_url"] = build_signed_image_url(source_storage_path)
            return res_item

        max_workers = min(4, max(1, len(items_raw))) if items_raw else 1
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(executor.map(_process_item, items_raw))

        return results

    def upscale_garment(
        self,
        item_id: str,
        user_id: str = "local_dev_user",
        imagen_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        item = self.db.get_wardrobe_item(item_id)
        if not item:
            raise ValueError(f"Wardrobe item '{item_id}' not found")
        if item.get("user_id") and user_id and item.get("user_id") != user_id:
            raise PermissionError("Not authorized to upscale this wardrobe item.")

        active_model = imagen_model or self.imagen_model
        request_id = f"upscale_{uuid.uuid4().hex[:8]}"

        crop_path = item.get("cropped_image_path")
        if not crop_path:
            raise ValueError(f"Wardrobe item '{item_id}' has no cropped image path")

        crop_bytes = self.storage_service.download_bytes(crop_path)

        label = item.get("label", "Garment")
        category = item.get("category", "tops")
        details = item.get("extracted_details") or {}

        details_desc = ""
        if isinstance(details, dict) and details:
            details_desc = f" Texture: {details.get('fabric_texture', 'high quality fabric')}. Primary color: {details.get('primary_color', 'as shown')}."

        prompt = GARMENT_UPSCALE_SYSTEM_PROMPT.format(
            LABEL=label,
            CATEGORY=category,
            EXTRACTED_DETAILS_PROMPT=details_desc,
        )

        generator = self.image_generator
        if not generator:
            generator = ImageGenerator(client=self.client, default_model=active_model, telemetry=self.telemetry)

        self._audit(
            "wardrobe_upscale_started",
            request_id,
            item_id=item_id,
            label=label,
            model=active_model,
        )

        # Mark as processing in DB immediately so clients see active status
        self.db.update_wardrobe_item_upscale(
            item_id=item_id,
            upscaled_image_path=None,
            upscale_status="processing",
        )

        try:
            gen_result = generator.generate_with_metrics(
                prompt=prompt,
                aspect_ratio="1:1",
                model=active_model,
                reference_images=[crop_bytes],
                image_size="4K",
                audit_request_id=request_id,
            )

            upscaled_bytes = standardize_image_to_srgb(gen_result.image_bytes, target_format="PNG")
            upscale_filename = f"{item_id}_upscaled.png"
            upscaled_storage_path = self.storage_service.upload_bytes(
                user_id=user_id,
                category="wardrobe/items",
                filename=upscale_filename,
                data=upscaled_bytes,
            )

            metrics = gen_result.metrics or {}
            upscale_cost = float(metrics.get("cost_usd", 0.0))
            upscale_tokens = int(metrics.get("total_token_count", 0))

            self.db.update_wardrobe_item_upscale(
                item_id=item_id,
                upscaled_image_path=upscaled_storage_path,
                upscale_status="completed",
                cost_usd=upscale_cost,
                tokens=upscale_tokens,
            )

            self._audit(
                "wardrobe_upscale_success",
                request_id,
                item_id=item_id,
                cost_usd=upscale_cost,
                tokens=upscale_tokens,
            )

            return {
                "id": item_id,
                "label": label,
                "category": category,
                "upscaled_image_path": upscaled_storage_path,
                "upscaled_image_url": build_signed_image_url(upscaled_storage_path),
                "upscale_status": "completed",
                "is_upscaled": True,
                "cost_usd": upscale_cost,
                "tokens": upscale_tokens,
            }
        except Exception as exc:
            self._audit("wardrobe_upscale_error", request_id, item_id=item_id, error=str(exc))
            self.db.update_wardrobe_item_upscale(
                item_id=item_id,
                upscaled_image_path=None,
                upscale_status="failed",
                upscale_error=str(exc),
            )
            raise

    def detect_clothing_regions(
        self,
        image_bytes: bytes,
        vision_model: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        active_model = vision_model or self.vision_model
        api_input = prepare_interaction_input([image_bytes, CLOTHING_REGION_DETECTION_PROMPT])

        try:
            raw_text, _ = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
                response_mime_type="application/json",
                response_schema=ClothingRegionDetectionResult,
            )
            parsed = parse_json_safely(raw_text, default={})
            regions = parsed.get("regions", []) if isinstance(parsed, dict) else []

            with Image.open(io.BytesIO(image_bytes)) as pil_img:
                img_w, img_h = pil_img.size

            normalized_regions = []
            for idx, r in enumerate(regions, start=1):
                if not isinstance(r, dict):
                    continue
                raw_box = r.get("box_2d") or r.get("bbox") or r.get("bounding_box") or {}
                norm_box = self._normalize_bbox(raw_box, img_w, img_h)
                if norm_box:
                    normalized_regions.append({
                        "id": r.get("id") or f"reg_{idx}",
                        "label": r.get("label") or r.get("description") or "Clothing region",
                        "category": r.get("category", "tops"),
                        "bbox": norm_box,
                    })
            return normalized_regions
        except Exception as e:
            logger.warning(f"Clothing region detection failed: {e}")
            return []

    def _heuristic_spatial_grounding(self, assignments: List[Dict[str, Any]]) -> Dict[str, Any]:
        grounded_pins = []
        for asgn in assignments:
            pin_num = asgn.get("pin_number", 1)
            drop_pos = asgn.get("drop_position") or {}
            x = float(drop_pos.get("x", 0.5)) if isinstance(drop_pos, dict) else 0.5
            y = float(drop_pos.get("y", 0.5)) if isinstance(drop_pos, dict) else 0.5
            cat = (asgn.get("category") or "tops").lower()
            label = asgn.get("item_label") or asgn.get("target_description") or "garment"

            if x < 0.35:
                h_desc = "on the left side of the frame"
                quad_h = "left"
            elif x > 0.65:
                h_desc = "on the right side of the frame"
                quad_h = "right"
            else:
                h_desc = "in the center of the frame"
                quad_h = "center"

            if y < 0.28 or any(w in label.lower() for w in ["hat", "cap", "beanie", "sunglass", "glasses"]):
                body_loc = "headwear and accessories area"
                quad_v = "upper"
            elif y > 0.68 or cat in ["bottoms", "footwear"]:
                body_loc = "lower garment area"
                quad_v = "lower"
            else:
                body_loc = "upper garment area"
                quad_v = "mid"

            spatial_anchor = f"{quad_v}-{quad_h} quadrant (x: {round(x*100)}%, y: {round(y*100)}%)"
            target_subject = f"The model located {h_desc}"

            grounded_pins.append({
                "pin_number": pin_num,
                "target_subject": target_subject,
                "body_location": body_loc,
                "spatial_anchor": spatial_anchor,
                "current_attire": "the existing clothing/styling at this position",
            })

        return {
            "grounded_pins": grounded_pins,
            "unmodified_subjects_guardrail": "Strictly preserve all other models, subjects, non-targeted facial features, clothing, and hairstyles in the scene exactly as shown in the reference image without any alterations.",
        }

    def ground_wardrobe_pins(
        self,
        generation_id: str,
        assignments: List[Dict[str, Any]],
        user_id: str = "local_dev_user",
        vision_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Coordinates spatial grounding pins (①②③) onto subject image, runs vision/heuristic grounding,
        and writes composition records to Firestore.
        """
        gen = self.db.get_generation(generation_id)
        if not gen:
            raise ValueError(f"Generation '{generation_id}' not found")

        active_model = vision_model or self.vision_model
        request_id = f"ground_{uuid.uuid4().hex[:8]}"
        started = time.perf_counter()

        # Load master image
        img_path = gen.get("master_image_path")
        if not img_path:
            raise ValueError(f"Generation '{generation_id}' has no master image path")
        img_bytes = self.storage_service.download_bytes(img_path)

        # Only detect clothing regions if an assignment lacks both explicit region_bbox and drop_position
        needs_region_lookup = any(
            isinstance(a, dict) and not a.get("region_bbox") and not a.get("drop_position")
            for a in assignments
        )
        detected_regions = (
            self.detect_clothing_regions(img_bytes, vision_model=active_model)
            if needs_region_lookup
            else []
        )

        created_assignments = []
        for idx, assign in enumerate(assignments):
            pin_num = assign.get("pin_number", idx + 1)
            item_id = assign.get("wardrobe_item_id")
            drop_pos = assign.get("drop_position") or {}
            target_desc = assign.get("target_description") or ""

            # Match region bbox
            region_bbox = assign.get("region_bbox")
            if not region_bbox and detected_regions:
                # Find matching detected region
                for dr in detected_regions:
                    bbox = dr.get("bbox") or dr.get("bounding_box") or [0, 0, 1, 1]
                    ymin, xmin, ymax, xmax = bbox
                    px = drop_pos.get("x", 0.5)
                    py = drop_pos.get("y", 0.5)
                    if xmin <= px <= xmax and ymin <= py <= ymax:
                        region_bbox = bbox
                        if not target_desc:
                            target_desc = dr.get("label") or dr.get("description", "")
                        break

            assignment_id = f"ca_{uuid.uuid4().hex[:8]}"
            assign_data = {
                "id": assignment_id,
                "generation_id": generation_id,
                "wardrobe_item_id": item_id,
                "pin_number": pin_num,
                "drop_position": drop_pos,
                "target_description": target_desc,
                "region_bbox": region_bbox,
            }
            created_assignments.append(assign_data)

        # Execute Vision grounding with heuristic fallback
        fallback_result = self._heuristic_spatial_grounding(assignments)
        if not assignments:
            return {
                "generation_id": generation_id,
                "assignments": [],
                "grounded_pins": [],
                "unmodified_subjects_guardrail": "Preserve all subjects and background elements exactly as shown.",
                "cost_usd": 0.0,
                "tokens": 0,
            }

        pin_lines = []
        for asgn in assignments:
            pin_num = asgn.get("pin_number", 1)
            drop_pos = asgn.get("drop_position") or {}
            x = float(drop_pos.get("x", 0.5)) if isinstance(drop_pos, dict) else 0.5
            y = float(drop_pos.get("y", 0.5)) if isinstance(drop_pos, dict) else 0.5
            label = asgn.get("item_label") or asgn.get("target_description") or "Garment"
            cat = asgn.get("category") or "tops"
            pin_lines.append(
                f"- Pin #{pin_num}: coordinate x={round(x*100)}%, y={round(y*100)}% | Assigned Garment: \"{label}\" ({cat})"
            )

        pin_text = "DROPPED GARMENT PINS TO ANALYZE:\n" + "\n".join(pin_lines)
        api_input = prepare_interaction_input([
            img_bytes,
            pin_text,
            SUBJECT_GROUNDING_PROMPT,
        ])

        self._audit(
            "wardrobe_grounding_request",
            request_id,
            pins_count=len(assignments),
            model=active_model,
        )

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
            )
            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            parsed = parse_json_safely(raw_text, default={})

            grounded_list = parsed.get("grounded_pins", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
            raw_guardrail = (parsed.get("unmodified_subjects_guardrail") if isinstance(parsed, dict) else None) or fallback_result["unmodified_subjects_guardrail"]
            guardrail = sanitize_prompt_for_safety(raw_guardrail)

            grounded_by_pin = {g.get("pin_number"): g for g in grounded_list if isinstance(g, dict)}
            final_grounded = []

            for fallback_pin in fallback_result["grounded_pins"]:
                p_num = fallback_pin["pin_number"]
                if p_num in grounded_by_pin:
                    v_pin = grounded_by_pin[p_num]
                    final_grounded.append({
                        "pin_number": p_num,
                        "target_subject": sanitize_prompt_for_safety(v_pin.get("target_subject") or fallback_pin["target_subject"]),
                        "body_location": sanitize_prompt_for_safety(v_pin.get("body_location") or fallback_pin["body_location"]),
                        "spatial_anchor": v_pin.get("spatial_anchor") or fallback_pin["spatial_anchor"],
                        "current_attire": sanitize_prompt_for_safety(v_pin.get("current_attire") or fallback_pin["current_attire"]),
                    })
                else:
                    final_grounded.append(fallback_pin)

            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            self._audit(
                "wardrobe_grounding_response",
                request_id,
                duration_ms=duration_ms,
                pins_grounded=len(final_grounded),
                tokens=usage_dict,
                cost_usd=cost_info["cost_usd"],
            )

            return {
                "generation_id": generation_id,
                "assignments": created_assignments,
                "grounded_pins": final_grounded,
                "unmodified_subjects_guardrail": guardrail,
                "cost_usd": float(cost_info["cost_usd"]),
                "tokens": usage_dict,
                "cost_breakdown": cost_info.get("breakdown", {}),
            }
        except Exception as exc:
            logger.warning(f"Vision subject grounding pre-pass failed ({exc}); using fallback heuristic.", exc_info=True)
            self._audit("wardrobe_grounding_error", request_id, error=str(exc))
            return {
                "generation_id": generation_id,
                "assignments": created_assignments,
                "grounded_pins": fallback_result["grounded_pins"],
                "unmodified_subjects_guardrail": fallback_result["unmodified_subjects_guardrail"],
                "cost_usd": 0.0,
                "tokens": {"prompt_token_count": 0, "candidates_token_count": 0, "total_token_count": 0},
                "cost_breakdown": {},
            }

    def generate_photo_scene_description(
        self,
        image_bytes: bytes,
        vision_model: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> str:
        """
        Analyzes an uploaded photograph and reverse-engineers a rich, 4-layer sequential Master Scene Description
        in evocative prose (matching Step 1's Master Generation Prompt style), recording usage telemetry and spend.
        """
        if not image_bytes:
            return ""

        active_model = vision_model or self.vision_model
        request_id = f"photo_ingest_{uuid.uuid4().hex[:8]}"
        api_input = prepare_interaction_input([image_bytes, PHOTO_INGESTION_SYSTEM_PROMPT])

        self._audit("photo_scene_description_request", request_id, model=active_model)

        try:
            raw_text, usage_dict = create_text_interaction(
                self.client,
                model=active_model,
                input_payload=api_input,
            )
            cost_info = calculate_cost(
                model=active_model,
                prompt_tokens=usage_dict["prompt_token_count"],
                candidates_tokens=usage_dict["candidates_token_count"],
            )
            if user_id and self.db:
                self.db.add_user_spend(
                    user_id=user_id,
                    cost_usd=float(cost_info["cost_usd"]),
                    tokens=int(usage_dict["total_token_count"]),
                )

            prose = (raw_text or "").strip()
            if prose.startswith("```") and prose.endswith("```"):
                prose = prose.strip("`").strip()
                if prose.lower().startswith("markdown") or prose.lower().startswith("text"):
                    prose = prose.split("\n", 1)[-1].strip()
            prose = sanitize_prompt_for_safety(prose)
            self._audit(
                "photo_scene_description_success",
                request_id,
                model=active_model,
                prose_length=len(prose),
                tokens=usage_dict,
                cost_usd=cost_info["cost_usd"],
            )
            return prose
        except Exception as e:
            logger.warning(f"Photo scene description generation failed: {e}")
            return ""
