"""High-resolution 4K master export restoration and multi-preset ZIP bundle service."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Dict, Optional
from PIL import Image

from app.db.database import FirestoreManager
from app.services.storage_service import StorageService
from app.services.image_generator import ImageGenerator
from app.utils.image_signing import build_signed_image_url
from app.utils.image_utils import (
    resize_and_crop,
    standardize_image_to_srgb,
)
from app.utils.logger import get_logger
from app.utils.telemetry import TelemetryLogger

logger = get_logger("export_service")

SUPPORTED_EXPORT_FORMATS: Dict[str, tuple[str, str]] = {
    "PNG": ("PNG", "png"),
    "JPG": ("JPEG", "jpg"),
    "JPEG": ("JPEG", "jpg"),
    "WEBP": ("WEBP", "webp"),
}

DEFAULT_UPSCALE_PROMPT = (
    "Restore, de-noise, and enhance the provided reference image as an authentic raw photo. "
    "Maximize optical resolution and crisp focus while strictly preserving original facial structures, "
    "visible skin pores, natural skin texture, realistic teeth texture, natural tooth alignment, authentic gum line, subtle dental translucency, "
    "minor skin blemishes, natural light, and overall composition. "
    "Focus on ensuring that all clothing, garments, fabric weaves, seams, and material textures are clear, tactile, and richly detailed."
)

BUNDLE_PRESETS: Dict[str, tuple[int, int]] = {
    "01_SocialFeed_1080x1350": (1080, 1350),      # 4:5 Social Feed
    "02_StoryMobile_1080x1920": (1080, 1920),     # 9:16 Story / Mobile
    "03_WideBanner_1440x780": (1440, 780),        # ~1.85:1 Banner
    "04_Square_1440x1440": (1440, 1440),          # 1:1 High-Res Square
    "05_LandscapeDisplay_1730x960": (1730, 960),  # ~1.8:1 Landscape
    "06_4KUHD_Landscape_3840x2160": (3840, 2160), # 16:9 4K UHD Landscape
    "07_4KPortrait_2160x3840": (2160, 3840),     # 9:16 4K Vertical / Poster
    "08_4KSquare_2160x2160": (2160, 2160),        # 1:1 4K Square Print
}


class ExportService:
    """
    Synchronous service responsible for high-resolution 4K master restoration exports
    and in-memory archive bundling.
    Composes ImageGenerator, StorageService, FirestoreManager, and TelemetryLogger.
    """

    def __init__(
        self,
        db_manager: FirestoreManager,
        image_generator: Optional[ImageGenerator] = None,
        storage_service: Optional[StorageService] = None,
        storage_dir: Optional[str] = None,
        audit_path: Optional[str] = None,
        generation_service: Optional[object] = None,
    ):
        self._db = db_manager
        self.db = db_manager
        self.storage_dir = storage_dir or "./storage"
        self.storage_service = storage_service or StorageService(storage_dir=self.storage_dir, environment="local")
        self.image_generator = image_generator
        if self.image_generator is None and generation_service is not None:
            self.image_generator = getattr(generation_service, "image_generator", None) or generation_service
        self.telemetry = TelemetryLogger(
            component="export_service",
        )

    @property
    def db_manager(self) -> FirestoreManager:
        return self._db

    @db_manager.setter
    def db_manager(self, value: FirestoreManager) -> None:
        self._db = value
        self.db = value

    def _audit(self, event_name: str, request_id: str, **kwargs: object) -> None:
        try:
            self.telemetry.record_event(
                component="export_service",
                event=event_name,
                request_id=request_id,
                **kwargs,
            )
        except Exception as err:
            logger.warning(f"Could not write export audit event: {err}")

    def _load_image_bytes(self, image_path: str) -> bytes:
        return self.storage_service.download_bytes(image_path)

    def prepare_export_master(
        self,
        generation_id: str,
        prompt_override: Optional[str] = None,
        user_id: str = "local_dev_user",
    ) -> Dict[str, object]:
        """
        Sends the chosen generation image to Gemini with an image restoration and upscale prompt,
        saves the high-quality 4K master file via StorageService, and links the new generation record.
        """
        audit_request_id = f"req_export_{uuid.uuid4().hex[:8]}"
        self._audit("export_prepare_started", audit_request_id, source_generation_id=generation_id)

        gen = self.db.get_generation(generation_id)
        if not gen:
            self._audit("export_prepare_error", audit_request_id, error=f"Generation '{generation_id}' not found")
            raise FileNotFoundError(f"Generation '{generation_id}' not found")
        if gen.get("user_id") and gen.get("user_id") != user_id:
            raise PermissionError("Not authorized to export this generation.")

        source_path = gen.get("master_image_path")
        if not source_path:
            raise FileNotFoundError(f"Generation '{generation_id}' has no master image path")
        source_bytes = self._load_image_bytes(source_path)

        prompt = prompt_override or DEFAULT_UPSCALE_PROMPT
        aspect_ratio = gen.get("aspect_ratio", "2:3")
        seed = gen.get("seed", 4289102)

        if not self.image_generator:
            raise RuntimeError("ImageGenerator not configured on ExportService")

        gen_result = self.image_generator.generate_with_metrics(
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            reference_images=[source_bytes],
            seed=seed,
            image_size="4K",
            audit_request_id=audit_request_id,
        )
        upscaled_bytes = standardize_image_to_srgb(gen_result.image_bytes, target_format="PNG")

        export_id = f"export_{uuid.uuid4().hex[:8]}"
        filename = f"{export_id}_4k.png"

        with Image.open(io.BytesIO(upscaled_bytes)) as pil_img:
            width, height = pil_img.size

        export_storage_path = self.storage_service.upload_bytes(
            user_id=user_id,
            category="generations",
            filename=filename,
            data=upscaled_bytes,
            content_type="image/png",
        )

        metrics = gen_result.metrics or {}
        call_cost = float(metrics.get("cost_usd", 0.0))
        call_tokens = int(metrics.get("total_token_count", 0))

        export_record = {
            "id": export_id,
            "parent_id": generation_id,
            "moodboard_id": gen.get("moodboard_id"),
            "is_baseline": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "schema_json": {
                "task": "4k_export_master",
                "source_generation_id": generation_id,
                "prompt": prompt,
            },
            "compiled_prompt": prompt,
            "negative_prompt": "",
            "seed": seed,
            "master_image_path": export_storage_path,
            "aspect_ratio": aspect_ratio,
            "resolution_width": width,
            "resolution_height": height,
            "model_name": self.image_generator.default_model,
            "cost_usd": call_cost,
            "tokens": call_tokens,
            "accumulated_cost_usd": round(float(gen.get("accumulated_cost_usd", 0.0)) + call_cost, 6),
            "accumulated_tokens": int(gen.get("accumulated_tokens", 0)) + call_tokens,
        }

        self.db.create_generation(user_id=user_id, gen_data=export_record)

        self._audit(
            "export_prepare_success",
            audit_request_id,
            export_id=export_id,
            dimensions={"width": width, "height": height},
            cost_usd=call_cost,
        )

        return {
            "export_generation_id": export_id,
            "source_generation_id": generation_id,
            "master_image_url": build_signed_image_url(export_storage_path),
            "width": width,
            "height": height,
            "aspect_ratio": aspect_ratio,
            "cost_usd": call_cost,
            "tokens": call_tokens,
        }

    def bundle_export_presets(
        self,
        generation_id: str,
        export_format: str = "PNG",
        jpeg_quality: int = 95,
        user_id: str = "local_dev_user",
    ) -> bytes:
        """
        Takes the chosen generation master image, crops and resizes it to all 8 standard publication
        aspect ratios and resolutions, and packages them in-memory into a ZIP archive.
        """
        audit_request_id = f"req_bundle_{uuid.uuid4().hex[:8]}"
        self._audit("export_bundle_started", audit_request_id, generation_id=generation_id)

        fmt_key = (export_format or "").strip().upper()
        if fmt_key not in SUPPORTED_EXPORT_FORMATS:
            raise ValueError(
                f"Unsupported export format '{export_format}'. Supported formats: PNG, JPEG, WEBP."
            )
        pil_format, ext = SUPPORTED_EXPORT_FORMATS[fmt_key]

        gen = self.db.get_generation(generation_id)
        if not gen:
            self._audit("export_bundle_error", audit_request_id, error=f"Generation '{generation_id}' not found")
            raise FileNotFoundError(f"Generation '{generation_id}' not found")
        if gen.get("user_id") and gen.get("user_id") != user_id:
            raise PermissionError("Not authorized to export this generation.")

        source_path = gen.get("master_image_path")
        if not source_path:
            raise FileNotFoundError(f"Generation '{generation_id}' has no master image path")
        source_bytes = standardize_image_to_srgb(self._load_image_bytes(source_path), target_format="PNG")

        zip_buf = io.BytesIO()
        with Image.open(io.BytesIO(source_bytes)) as opened_master:
            master_img = opened_master.convert("RGB") if opened_master.mode != "RGB" else opened_master
            with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zip_file:
                save_kwargs = {"quality": jpeg_quality} if pil_format in ("JPEG", "WEBP") else {}

                # 1. Include the pristine original master image
                orig_buf = io.BytesIO()
                master_img.save(orig_buf, format=pil_format, **save_kwargs)
                zip_file.writestr(f"00_Master_Original_{master_img.width}x{master_img.height}.{ext}", orig_buf.getvalue())

                # 2. Render and package all presets
                for preset_name, (target_w, target_h) in BUNDLE_PRESETS.items():
                    cropped = resize_and_crop(master_img, target_w, target_h)
                    img_buf = io.BytesIO()
                    cropped.save(img_buf, format=pil_format, **save_kwargs)
                    zip_file.writestr(f"{preset_name}.{ext}", img_buf.getvalue())

                # 3. Include lineage metadata manifest
                manifest = {
                    "generation_id": generation_id,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "aspect_ratio": gen.get("aspect_ratio"),
                    "seed": gen.get("seed"),
                    "model_name": gen.get("model_name"),
                    "compiled_prompt": gen.get("compiled_prompt"),
                    "negative_prompt": gen.get("negative_prompt"),
                    "accumulated_cost_usd": gen.get("accumulated_cost_usd"),
                    "presets_included": list(BUNDLE_PRESETS.keys()),
                }
                zip_file.writestr("manifest.json", json.dumps(manifest, indent=2))

        self._audit("export_bundle_success", audit_request_id, presets_count=len(BUNDLE_PRESETS))
        return zip_buf.getvalue()
