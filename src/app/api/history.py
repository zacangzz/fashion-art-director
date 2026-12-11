"""Generation history, lineage traversal, and workspace restoration endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from app.auth.firebase_auth import get_current_user
from app.db.database import FirestoreManager
from app.dependencies import get_db_manager
from app.schemas.domain import (
    GenerationRecordResponse,
    HistoryResponse,
    LineageResponse,
)
from app.utils.image_signing import build_signed_image_url
from app.utils.logger import get_logger

logger = get_logger("api_history")
router = APIRouter(prefix="/api", tags=["history"])


def _to_generation_response(r: dict) -> GenerationRecordResponse:
    master_path = r.get("master_image_path", "")
    raw_mask = r.get("mask_image_url")
    signed_mask = build_signed_image_url(raw_mask) if raw_mask else None
    inpaint_meta = r.get("inpaint_metadata")
    if isinstance(inpaint_meta, dict) and signed_mask:
        inpaint_meta = {**inpaint_meta, "mask_url": signed_mask}
    return GenerationRecordResponse(
        id=r["id"],
        parent_id=r.get("parent_id"),
        moodboard_id=r.get("moodboard_id"),
        is_baseline=bool(r.get("is_baseline", False)),
        created_at=r.get("created_at", ""),
        schema_json=r.get("schema_json") or {},
        compiled_prompt=r.get("compiled_prompt") or r.get("prompt", ""),
        negative_prompt=r.get("negative_prompt", "") or "",
        seed=r.get("seed", 0),
        master_image_url=build_signed_image_url(master_path) if master_path else build_signed_image_url(f"{r['id']}_master.png"),
        mask_image_url=signed_mask,
        inpaint_metadata=inpaint_meta,
        aspect_ratio=r.get("aspect_ratio", "1:1"),
        resolution_width=r.get("resolution_width", 3840),
        resolution_height=r.get("resolution_height", 3840),
        model_name=r.get("model_name"),
        cost_usd=float(r.get("cost_usd") or 0.0),
        cost_sgd=float(r.get("cost_sgd") or 0.0),
        exchange_rate=r.get("exchange_rate"),
        tokens=int(r.get("tokens") or 0),
        accumulated_cost_usd=float(r.get("accumulated_cost_usd") or 0.0),
        accumulated_cost_sgd=float(r.get("accumulated_cost_sgd") or 0.0),
        accumulated_tokens=int(r.get("accumulated_tokens") or 0),
    )


def _get_owned_generation(db_manager: FirestoreManager, generation_id: str, user_id: str) -> dict:
    rec = db_manager.get_generation(generation_id)
    if not rec or (rec.get("user_id") and rec.get("user_id") != user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Generation '{generation_id}' not found",
        )
    return rec


@router.get("/history", response_model=HistoryResponse)
def get_history(
    user: dict = Depends(get_current_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """Returns full list of generations for the authenticated user."""
    try:
        records = db_manager.list_generations(user_id=user["uid"])
        return HistoryResponse(generations=[_to_generation_response(r) for r in records])
    except Exception as exc:
        logger.error(f"Failed to fetch history: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch history.",
        )


@router.get("/generations/{generation_id}", response_model=GenerationRecordResponse)
def get_generation(
    generation_id: str,
    user: dict = Depends(get_current_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """Fetches single generation record by ID owned by the authenticated user."""
    rec = _get_owned_generation(db_manager, generation_id, user["uid"])
    return _to_generation_response(rec)


@router.get("/generations/{generation_id}/lineage", response_model=LineageResponse)
def get_generation_lineage(
    generation_id: str,
    user: dict = Depends(get_current_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """Returns ancestors and direct descendants for an owned generation."""
    _get_owned_generation(db_manager, generation_id, user["uid"])
    lineage = db_manager.get_lineage(generation_id)
    if not lineage.get("current"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Generation '{generation_id}' not found",
        )
    uid = user["uid"]
    ancestors = [r for r in lineage["ancestors"] if not r.get("user_id") or r.get("user_id") == uid]
    descendants = [r for r in lineage["descendants"] if not r.get("user_id") or r.get("user_id") == uid]
    return LineageResponse(
        root_id=lineage["root_id"],
        ancestors=[_to_generation_response(r) for r in ancestors],
        descendants=[_to_generation_response(r) for r in descendants],
    )


@router.post("/generations/{generation_id}/restore", response_model=GenerationRecordResponse)
def restore_generation(
    generation_id: str,
    user: dict = Depends(get_current_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """Returns state for workspace restoration of an owned generation."""
    rec = _get_owned_generation(db_manager, generation_id, user["uid"])
    return _to_generation_response(rec)
