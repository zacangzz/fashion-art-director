"""Admin-only telemetry, trace, and database inspection endpoints."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.auth.firebase_auth import get_admin_user
from app.db.database import FirestoreManager
from app.dependencies import get_db_manager
from app.utils.logger import get_logger
from app.utils.telemetry import (
    get_generation_runs,
    get_request_lifecycle_trace,
    get_telemetry_summary_stats,
    query_audit_events,
)

logger = get_logger("api_telemetry")

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


class TelemetryEventsResponse(BaseModel):
    total: int
    limit: int
    offset: int
    events: List[Dict[str, Any]]


class TelemetryRunsResponse(BaseModel):
    total: int
    limit: int
    offset: int
    runs: List[Dict[str, Any]]


class TelemetryStatsResponse(BaseModel):
    total_events: int
    error_count: int
    success_rate: float
    total_cost_usd: Optional[float] = 0.0
    total_tokens: Optional[int] = 0
    cost_by_component: Optional[Dict[str, float]] = None
    components: Dict[str, int]
    event_types: Dict[str, int]
    average_latencies_ms: Dict[str, float]


class SystemLogsResponse(BaseModel):
    total_lines: int
    logs: List[str]


@router.get("/runs", response_model=TelemetryRunsResponse)
def list_generation_runs(
    component: Optional[str] = Query(None, description="Filter by component"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status (success, error)"),
    search: Optional[str] = Query(None, description="Search across request ID, prompt, models"),
    limit: int = Query(50, ge=1, le=200, description="Max runs to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Returns grouped end-to-end generation runs."""
    try:
        res = get_generation_runs(
            db=db_manager.db,
            component=component,
            status=status_filter,
            search=search,
            limit=limit,
            offset=offset,
        )
        return TelemetryRunsResponse(**res)
    except Exception as exc:
        logger.error(f"Failed to load telemetry runs: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load telemetry runs.",
        )


@router.get("/events", response_model=TelemetryEventsResponse)
def list_telemetry_events(
    component: Optional[str] = Query(None, description="Filter by component"),
    event: Optional[str] = Query(None, description="Filter by event name"),
    request_id: Optional[str] = Query(None, description="Filter by request ID"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status (success, error, started)"),
    search: Optional[str] = Query(None, description="Text search query across audit records"),
    limit: int = Query(100, ge=1, le=500, description="Max number of events to return"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Queries structured audit events across Firestore telemetry collection."""
    try:
        res = query_audit_events(
            db=db_manager.db,
            component=component,
            event=event,
            request_id=request_id,
            status=status_filter,
            search=search,
            limit=limit,
            offset=offset,
        )
        return TelemetryEventsResponse(**res)
    except Exception as exc:
        logger.error(f"Failed to query telemetry events: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to query telemetry events.",
        )


@router.get("/events/{request_id}", response_model=List[Dict[str, Any]])
def get_request_trace(
    request_id: str,
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Fetches chronological lifecycle trace events for a request ID."""
    try:
        return get_request_lifecycle_trace(db=db_manager.db, request_id=request_id)
    except Exception as exc:
        logger.error(f"Failed to load request trace for {request_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load request trace.",
        )


@router.get("/stats", response_model=TelemetryStatsResponse)
def get_telemetry_stats(
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Returns aggregated metrics and performance telemetry."""
    try:
        stats_data = get_telemetry_summary_stats(db=db_manager.db)
        return TelemetryStatsResponse(**stats_data)
    except Exception as exc:
        logger.error(f"Failed to compute telemetry statistics: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to compute telemetry statistics.",
        )


@router.get("/logs", response_model=SystemLogsResponse)
def get_system_logs(
    lines: int = Query(200, ge=10, le=1000, description="Number of tail log lines to fetch"),
    level: Optional[str] = Query(None, description="Filter lines containing a specific log level"),
    admin_user: dict = Depends(get_admin_user),
):
    """(Admin only) Structured stdout logging status."""
    return SystemLogsResponse(
        total_lines=1,
        logs=["[INFO] Cloud Logging / stdout structured stream active. View Cloud Logging in GCP Console for full stream."],
    )


@router.get("/db/summary")
def get_database_summary(
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Returns collection metadata and document counts."""
    try:
        summary = db_manager.get_tables_summary()
        return {"tables": summary}
    except Exception as exc:
        logger.error(f"Failed to inspect database summary: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to inspect database summary.",
        )


@router.get("/db/{table_name}")
def get_database_table_records(
    table_name: str,
    limit: int = Query(50, ge=1, le=200, description="Max rows to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    admin_user: dict = Depends(get_admin_user),
    db_manager: FirestoreManager = Depends(get_db_manager),
):
    """(Admin only) Returns paginated documents from an allowed Firestore collection."""
    try:
        return db_manager.get_table_records(table_name, limit=limit, offset=offset)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.error(f"Database query failed on table '{table_name}': {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database query failed.",
        )
