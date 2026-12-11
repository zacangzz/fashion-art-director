"""Canvas Studio targeted inpainting API route."""

from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.auth.firebase_auth import check_daily_spend_cap, get_current_user
from app.config import get_settings
from app.dependencies import get_generation_service
from app.schemas.domain import InpaintResponse
from app.services.generation_service import GenerationService
from app.utils.error_handler import parse_and_raise_http_error
from app.utils.upload_utils import ALLOWED_IMAGE_MIMES, read_validated_upload

router = APIRouter(prefix="/api", tags=["inpaint"])


@router.post("/inpaint", response_model=InpaintResponse, dependencies=[Depends(check_daily_spend_cap)])
def inpaint_image(
    image: UploadFile = File(...),
    mask: UploadFile = File(...),
    prompt: str = Form(...),
    generation_id: Optional[str] = Form(None),
    negative_prompt: Optional[str] = Form(None),
    seed: Optional[int] = Form(None),
    aspect_ratio: Optional[str] = Form(None),
    imagen_model: Optional[str] = Form(None),
    user: dict = Depends(get_current_user),
    generation_service: GenerationService = Depends(get_generation_service),
):
    """
    Canvas Studio: Targeted inpainting using a source image, black & white mask, and natural language prompt.
    """
    settings = get_settings()
    eff_imagen_model = imagen_model or settings.IMAGEN_MODEL
    if not prompt or not prompt.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inpaint prompt cannot be empty. Please describe the desired change.",
        )

    try:
        image_bytes, _, _ = read_validated_upload(image, allowed_mimes=ALLOWED_IMAGE_MIMES)
        mask_bytes, _, _ = read_validated_upload(mask, allowed_mimes=ALLOWED_IMAGE_MIMES)

        result = generation_service.inpaint_region(
            parent_id=generation_id or "",
            image_bytes=image_bytes,
            mask_bytes=mask_bytes,
            prompt=prompt.strip(),
            negative_prompt=negative_prompt,
            seed=seed,
            aspect_ratio=aspect_ratio,
            imagen_model=eff_imagen_model,
            user_id=user["uid"],
        )
        return InpaintResponse(**result)
    except HTTPException:
        raise
    except Exception as exc:
        parse_and_raise_http_error(exc, model_name=eff_imagen_model, context="Canvas Studio Inpainting")
