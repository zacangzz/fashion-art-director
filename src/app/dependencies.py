"""FastAPI dependency providers for Firestore, Storage, and Gemini services."""

from functools import lru_cache
from fastapi import HTTPException, status
from google import genai
from google.genai import types

from app.config import get_settings
from app.firebase_init import get_storage_bucket, get_firestore_client
from app.db.database import FirestoreManager
from app.services.storage_service import StorageService
from app.services.image_generator import ImageGenerator
from app.services.vision_service import VisionService
from app.services.wardrobe_service import WardrobeService
from app.services.prop_service import PropService
from app.services.generation_service import GenerationService
from app.services.export_service import ExportService
from app.utils.telemetry import TelemetryLogger


@lru_cache()
def get_db_manager() -> FirestoreManager:
    settings = get_settings()
    client = get_firestore_client(settings.GCP_PROJECT_ID)
    return FirestoreManager(client)


@lru_cache()
def get_storage_service() -> StorageService:
    settings = get_settings()
    bucket = get_storage_bucket(settings.GCS_BUCKET)
    return StorageService(bucket=bucket, environment=settings.ENVIRONMENT, storage_dir=settings.STORAGE_DIR)


@lru_cache()
def get_gemini_client() -> genai.Client:
    settings = get_settings()
    timeout_ms = settings.GENAI_TIMEOUT_SECONDS * 1000
    http_opts = types.HttpOptions(timeout=timeout_ms)
    api_key = settings.GEMINI_API_KEY or "dummy_api_key_for_unconfigured_env"
    return genai.Client(api_key=api_key, http_options=http_opts)



@lru_cache()
def get_image_generator() -> ImageGenerator:
    settings = get_settings()
    client = get_gemini_client()
    telemetry = TelemetryLogger(
        component="generation",
    )
    return ImageGenerator(
        client=client,
        default_model=settings.IMAGEN_MODEL,
        telemetry=telemetry,
    )


@lru_cache()
def get_vision_service() -> VisionService:
    settings = get_settings()
    return VisionService(
        api_key=settings.GEMINI_API_KEY,
        model_name=settings.VISION_MODEL,
        client=get_gemini_client(),
    )


@lru_cache()
def get_wardrobe_service() -> WardrobeService:
    settings = get_settings()
    return WardrobeService(
        db_manager=get_db_manager(),
        storage_service=get_storage_service(),
        api_key=settings.GEMINI_API_KEY,
        vision_model=settings.VISION_MODEL,
        imagen_model=settings.IMAGEN_MODEL,
        client=get_gemini_client(),
        image_generator=get_image_generator(),
    )


@lru_cache()
def get_prop_service() -> PropService:
    settings = get_settings()
    return PropService(
        db_manager=get_db_manager(),
        storage_service=get_storage_service(),
        api_key=settings.GEMINI_API_KEY,
        vision_model=settings.VISION_MODEL,
        imagen_model=settings.IMAGEN_MODEL,
        client=get_gemini_client(),
        image_generator=get_image_generator(),
    )


@lru_cache()
def get_generation_service() -> GenerationService:
    settings = get_settings()
    ws = get_wardrobe_service()
    ps = get_prop_service()
    vs = get_vision_service()
    return GenerationService(
        db_manager=get_db_manager(),
        storage_service=get_storage_service(),
        api_key=settings.GEMINI_API_KEY,
        model_name=settings.IMAGEN_MODEL,
        wardrobe_service=ws,
        prop_service=ps,
        vision_service=vs,
        client=get_gemini_client(),
        image_generator=get_image_generator(),
    )


@lru_cache()
def get_export_service() -> ExportService:
    return ExportService(
        db_manager=get_db_manager(),
        storage_service=get_storage_service(),
        image_generator=get_image_generator(),
    )


def enforce_daily_spend_cap(db_manager: FirestoreManager, user_id: str) -> None:
    """Raises HTTP 429 when `DAILY_SPEND_CAP_USD > 0` and user's daily spend meets/exceeds cap."""
    settings = get_settings()
    cap = float(settings.DAILY_SPEND_CAP_USD or 0.0)
    if cap <= 0 or not user_id or user_id in ("anonymous", "public_anonymous"):
        return
    spent = db_manager.get_user_daily_spend_usd(user_id)
    if spent >= cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily spend cap of ${cap:.2f} USD reached (${spent:.2f} spent today).",
        )
