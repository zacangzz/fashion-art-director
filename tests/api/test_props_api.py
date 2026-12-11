"""Props Studio API endpoint tests.

Reading order:
1. Sheet upload, single upload, list, upscale, single delete, and clear-all flow (`test_props_api_endpoints`).
"""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.auth.firebase_auth import get_current_user
from app.db.database import FirestoreManager
from app.dependencies import get_prop_service, get_storage_service
from app.main import app
from app.services.prop_service import PropService
from app.services.storage_service import StorageService


def test_props_api_endpoints(
    api_client: TestClient,
    db_manager: FirestoreManager,
    sample_png_bytes: bytes,
) -> None:
    """Verify props upload, listing, upscaling, and deletion API endpoints."""
    mock_storage = MagicMock(spec=StorageService)
    mock_storage.upload_bytes.side_effect = lambda *args, **kw: f"mock/{kw.get('filename', 'test.png')}"
    mock_storage.get_signed_download_url.side_effect = lambda p: f"http://mock-storage/{p}"

    mock_prop_service = MagicMock(spec=PropService)
    mock_prop_service.segment_and_save_sheet.return_value = [
        {
            "id": "prop_api_01",
            "label": "Armchair",
            "category": "furniture",
            "image_url": "http://mock/armchair.png",
            "is_upscaled": False,
            "upscale_status": "pending",
        }
    ]
    mock_prop_service.upload_single_prop.return_value = {
        "id": "prop_api_02",
        "label": "Coffee Mug",
        "category": "tableware",
        "image_url": "http://mock/mug.png",
        "is_upscaled": False,
        "upscale_status": "pending",
    }
    mock_prop_service.upscale_prop.return_value = {
        "id": "prop_api_01",
        "label": "Armchair",
        "category": "furniture",
        "upscale_status": "completed",
        "is_upscaled": True,
        "upscaled_image_url": "http://mock/armchair_hd.png",
        "cost_sgd": 0.05,
        "cost_usd": 0.038,
    }

    app.dependency_overrides[get_prop_service] = lambda: mock_prop_service
    app.dependency_overrides[get_storage_service] = lambda: mock_storage
    app.dependency_overrides[get_current_user] = lambda: {"uid": "local_dev_user", "email": "dev@studio.local"}

    res = api_client.post("/api/props/upload-sheet", files={"file": ("sheet.png", sample_png_bytes, "image/png")})
    assert res.status_code == 200
    data = res.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["label"] == "Armchair"

    res_single = api_client.post(
        "/api/props/upload-single",
        files={"file": ("mug.png", sample_png_bytes, "image/png")},
        data={"category": "tableware"},
    )
    assert res_single.status_code == 200
    data_single = res_single.json()
    assert len(data_single["items"]) == 1
    assert data_single["items"][0]["category"] == "tableware"

    db_manager.create_prop_item(
        user_id="local_dev_user",
        item_data={
            "id": "prop_api_01",
            "label": "Armchair",
            "category": "furniture",
            "cropped_image_path": "mock/armchair.png",
        },
    )
    res_list = api_client.get("/api/props/items")
    assert res_list.status_code == 200
    assert len(res_list.json()["items"]) == 1

    res_upscale = api_client.post("/api/props/items/prop_api_01/upscale")
    assert res_upscale.status_code == 200
    assert res_upscale.json()["upscale_status"] == "completed"

    res_del = api_client.delete("/api/props/items/prop_api_01")
    assert res_del.status_code == 200
    assert res_del.json()["status"] == "deleted"

    res_del_all = api_client.delete("/api/props/items")
    assert res_del_all.status_code == 200
    assert res_del_all.json()["status"] == "deleted"
