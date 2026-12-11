"""Wardrobe Studio API endpoint tests.

Reading order:
1. End-to-end wardrobe list, upload, upscale, and delete route flow (`test_wardrobe_api_endpoints`).
"""

import json

from fastapi.testclient import TestClient

from app.db.database import FirestoreManager
from app.dependencies import get_wardrobe_service
from app.main import app
from app.services.image_generator import ImageGenerator
from app.services.storage_service import StorageService
from app.services.wardrobe_service import WardrobeService
from fakes import make_mock_interactions_client


def test_wardrobe_api_endpoints(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify `/api/wardrobe/*` list, upload, upscale, and delete endpoints."""
    mock_client = make_mock_interactions_client(
        png_bytes=sample_png_bytes,
        text=json.dumps({
            "items": [
                {
                    "label": "Emerald Silk Shirt",
                    "category": "tops",
                    "bounding_box": [10, 10, 80, 80],
                }
            ]
        }),
        prompt_tokens=100,
        candidate_tokens=100,
        raw_image_bytes=True,
    )
    image_generator = ImageGenerator(client=mock_client)
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        storage_dir=storage_service.storage_dir,
        client=mock_client,
        image_generator=image_generator,
    )
    app.dependency_overrides[get_wardrobe_service] = lambda: wardrobe_service

    res = api_client.get("/api/wardrobe/items")
    assert res.status_code == 200
    assert res.json() == {"items": []}

    upload_res = api_client.post(
        "/api/wardrobe/upload",
        files={"file": ("test_sheet.png", sample_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    data = upload_res.json()
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["label"] == "Emerald Silk Shirt"
    assert item["category"] == "tops"
    assert item["image_url"].startswith("/api/images/")
    item_id = item["id"]

    list_res = api_client.get("/api/wardrobe/items")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == item_id
    assert items[0]["image_url"].startswith("/api/images/")

    upscale_res = api_client.post(f"/api/wardrobe/items/{item_id}/upscale", json={})
    assert upscale_res.status_code == 200
    upscale_data = upscale_res.json()
    assert upscale_data["id"] == item_id
    assert upscale_data["upscale_status"] == "completed"
    assert upscale_data["is_upscaled"] is True
    assert upscale_data["upscaled_image_url"].startswith("/api/images/")

    del_res = api_client.delete(f"/api/wardrobe/items/{item_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "deleted"

    list_res_after = api_client.get("/api/wardrobe/items")
    assert list_res_after.status_code == 200
    assert len(list_res_after.json()["items"]) == 0
