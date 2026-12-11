"""FastAPI application entrypoint, middleware, and edge image delivery."""

import asyncio
import mimetypes
import os
import time
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api import auth, config, export, generation, history, inpaint, moodboard, props, refinement, telemetry, wardrobe
from app.config import get_settings
from app.dependencies import get_db_manager, get_storage_service
from app.firebase_init import initialize_firebase
from app.services.storage_service import StorageService
from app.utils.currency_service import sync_daily_exchange_rate
from app.utils.image_signing import SAFE_SERVABLE_MIME_TYPES, normalize_storage_path, verify_signed_image_url
from app.utils.logger import get_logger, setup_logging
from app.utils.telemetry import (
    TelemetryLogger,
    generate_request_id,
    set_current_request_id,
    shutdown_telemetry_executor,
)

# Initialize structured logging
setup_logging()
logger = get_logger("main")
telemetry_logger = TelemetryLogger(component="api")
settings = get_settings()


class GetOnlyStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        if scope["method"] not in ("GET", "HEAD"):
            raise HTTPException(status_code=404)
        return await super().get_response(path, scope)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting Fashion Art Director backend (ENV={settings.ENVIRONMENT})...")
    initialize_firebase()

    # Seed model pricing tiers and sync daily USD/SGD exchange rate off the event loop
    def _startup_sync() -> None:
        db = get_db_manager()
        db.seed_model_pricing()
        sync_daily_exchange_rate(db=db.db)

    try:
        await asyncio.to_thread(_startup_sync)
    except Exception as exc:
        logger.warning(f"Startup initialization notice (pricing/currency): {exc}")

    logger.info(
        f"Studio backend ready. GCP Project: '{settings.GCP_PROJECT_ID}', "
        f"GCS Bucket: '{settings.GCS_BUCKET}', Vision model: '{settings.VISION_MODEL}', "
        f"Imagen model: '{settings.IMAGEN_MODEL}'"
    )
    yield
    shutdown_telemetry_executor(wait=True)
    logger.info("Studio backend shutting down.")


_is_prod = settings.ENVIRONMENT == "production"
app = FastAPI(
    title="Fashion Art Director API",
    description="Backend API for Vision Analysis, Lookbook Wardrobe Studio & High-Fashion Image Generation",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    path = request.url.path
    method = request.method

    # Extract or generate request ID & trace ID
    req_id = request.headers.get("X-Request-ID") or generate_request_id("req")
    set_current_request_id(req_id)

    try:
        response = await call_next(request)
        process_time = (time.time() - start_time) * 1000
        response.headers["X-Request-ID"] = req_id

        # Log and audit API requests
        if path.startswith("/api") or path == "/health":
            logger.info(f"{method} {path} -> {response.status_code} ({process_time:.1f}ms)")
            if path.startswith("/api") and not path.startswith("/api/telemetry") and not path.startswith("/api/images"):
                telemetry_logger.record_event(
                    event="api_response",
                    request_id=req_id,
                    component="api",
                    status="success" if response.status_code < 400 else "error",
                    duration_ms=process_time,
                    inputs={"method": method, "path": path, "query_params": dict(request.query_params)},
                    outputs={"status_code": response.status_code},
                )
        return response
    except Exception as exc:
        process_time = (time.time() - start_time) * 1000
        logger.error(f"{method} {path} FAILED after {process_time:.1f}ms: {exc}", exc_info=True)
        if path.startswith("/api"):
            telemetry_logger.record_event(
                event="api_error",
                request_id=req_id,
                component="api",
                status="error",
                duration_ms=process_time,
                inputs={"method": method, "path": path, "query_params": dict(request.query_params)},
                error=str(exc),
            )
        raise
    finally:
        set_current_request_id(None)


# Configure CORS without wildcard '*' when allow_credentials=True
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:7860",
        "http://127.0.0.1:7860",
        "https://ai-art-director-prod.web.app",
        "https://ai-art-director-prod.firebaseapp.com",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API Routers
app.include_router(config.router)
app.include_router(auth.router)
app.include_router(moodboard.router)
app.include_router(generation.router)
app.include_router(history.router)
app.include_router(export.router)
app.include_router(inpaint.router)
app.include_router(refinement.router)
app.include_router(wardrobe.router)
app.include_router(props.router)
app.include_router(telemetry.router)


def _safe_media_type(path: str) -> str:
    guessed, _ = mimetypes.guess_type(path)
    if guessed in SAFE_SERVABLE_MIME_TYPES:
        return guessed
    return "application/octet-stream"


# Edge Image Delivery & HMAC-Signed URL Proxy
@app.get("/api/images/{file_path:path}")
def serve_image(
    file_path: str,
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None),
    storage_service: StorageService = Depends(get_storage_service),
):
    """
    Edge image delivery route guarded by path validation and HMAC expiring signatures.
    """
    try:
        clean_path = normalize_storage_path(file_path)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid image path.")

    if not verify_signed_image_url(clean_path, exp, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired image signature.")

    media_type = _safe_media_type(clean_path)
    security_headers = {
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }

    if storage_service.is_local:
        try:
            local_path = storage_service.get_local_file_path(clean_path)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid image path.")
        if os.path.exists(local_path):
            return FileResponse(local_path, media_type=media_type, headers=security_headers)
        raise HTTPException(status_code=404, detail="Image not found.")

    try:
        data = storage_service.download_bytes(clean_path)
        return Response(content=data, media_type=media_type, headers=security_headers)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Image not found on cloud storage.")
    except Exception as exc:
        logger.error(f"Error serving cloud image '{clean_path}': {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error serving cloud image.")


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "title": app.title,
        "version": app.version,
        "environment": settings.ENVIRONMENT,
    }


frontend_dist_dir = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
index_file = os.path.join(frontend_dist_dir, "index.html")


@app.get("/telemetry", response_class=HTMLResponse)
@app.get("/observability", response_class=HTMLResponse)
def serve_telemetry_page():
    if os.path.exists(index_file):
        with open(index_file, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(
        content="""
        <!DOCTYPE html>
        <html>
        <head><title>Observability & Telemetry - Studio</title></head>
        <body style="background:#090b10;color:#f8fafc;font-family:sans-serif;text-align:center;padding:50px;">
            <h2>Studio Observability & Telemetry</h2>
            <p>Please open the frontend at <a style="color:#6366f1;font-weight:bold;" href="/observability">/observability</a></p>
        </body>
        </html>
        """
    )


# Mount built frontend SPA if src/frontend/dist exists, else provide informative index landing page
if os.path.exists(frontend_dist_dir) and os.path.exists(index_file):
    app.mount("/", GetOnlyStaticFiles(directory=frontend_dist_dir, html=True), name="static_frontend")
else:
    @app.get("/", response_class=HTMLResponse)
    def fallback_index():
        return """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Fashion Art Director Studio - Backend Ready</title>
            <style>
                body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f1117; color: #f8fafc; padding: 40px; text-align: center; }
                .card { background: #1a1d26; border: 1px solid #2e3345; border-radius: 12px; max-width: 600px; margin: 40px auto; padding: 30px; }
                h1 { color: #6366f1; font-size: 1.5rem; }
                p { color: #94a3b8; line-height: 1.6; }
                code { background: #000; padding: 3px 8px; border-radius: 4px; color: #38bdf8; font-family: monospace; }
                a { color: #6366f1; text-decoration: none; font-weight: bold; }
            </style>
        </head>
        <body>
            <div class="card">
                <h1>Fashion Art Director API is Running</h1>
                <p>The backend API is active on port <code>7860</code>.</p>
                <p><a href="/health">Check Health Status</a> &bull; <a href="/telemetry">Observability & Telemetry</a> &bull; <a href="/docs">Interactive API Docs</a></p>
            </div>
        </body>
        </html>
        """
