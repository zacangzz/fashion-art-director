"""Export bundle API endpoint tests.

Reading order:
1. `POST /api/export/bundle` ZIP archive response test (`test_export_api_bundle_endpoint`).
"""

import io
import zipfile

from fastapi.testclient import TestClient

from app.db.database import FirestoreManager
from app.dependencies import get_export_service
from app.main import app
from app.services.export_service import ExportService
from app.services.storage_service import StorageService
from fakes import make_png_bytes


def test_export_api_bundle_endpoint(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Verify `POST /api/export/bundle` returns a ZIP containing master, 8 presets, and manifest."""
    master_rel_path = storage_service.upload_bytes(
        user_id="local_dev_user",
        category="generations",
        filename="gen_test123_master.png",
        data=make_png_bytes(2000, 2000, color=(100, 150, 200)),
        content_type="image/png",
    )
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_test123",
            "parent_id": None,
            "moodboard_id": "mb_456",
            "compiled_prompt": "cinematic realism vintage sports car",
            "negative_prompt": "blurry",
            "seed": 42,
            "master_image_path": master_rel_path,
            "aspect_ratio": "1:1",
            "resolution_width": 2000,
            "resolution_height": 2000,
            "accumulated_cost_usd": 0.04,
        },
    )

    export_service = ExportService(db_manager=db_manager, storage_service=storage_service)
    app.dependency_overrides[get_export_service] = lambda: export_service

    response = api_client.post("/api/export/bundle", json={"generation_id": "gen_test123"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "bundle_gen_test123.zip" in response.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(response.content), "r") as zf:
        assert len(zf.namelist()) == 10
