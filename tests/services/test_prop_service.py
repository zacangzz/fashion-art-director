"""PropService sheet segmentation and single-prop upload tests.

Reading order:
1. Lookbook/prop sheet segmentation (`test_prop_service_segmentation_mocked`).
2. Single-prop ingestion (`test_prop_service_single_upload_mocked`).
"""

import json
from unittest.mock import MagicMock

from app.db.database import FirestoreManager
from app.services.prop_service import PropService
from app.services.storage_service import StorageService
from fakes import make_mock_interactions_client


def test_prop_service_segmentation_mocked(
    db_manager: FirestoreManager,
    sample_png_bytes: bytes,
) -> None:
    """Verify `segment_and_save_sheet` parses bounding boxes and persists prop items."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "items": [
                {
                    "label": "Vintage Brass Table Lamp",
                    "category": "lighting",
                    "bounding_box": [10, 10, 80, 80],
                }
            ]
        })
    )
    mock_storage = MagicMock(spec=StorageService)
    mock_storage.upload_bytes.side_effect = lambda *args, **kw: f"mock/{kw.get('filename', 'test.png')}"
    mock_storage.get_signed_download_url.side_effect = lambda p: f"http://mock-storage/{p}"

    prop_service = PropService(
        db_manager=db_manager,
        storage_service=mock_storage,
        api_key="dummy_key",
        vision_model="gemini-3.7-flash",
        imagen_model="gemini-3.1-flash-image",
        client=mock_client,
    )

    items = prop_service.segment_and_save_sheet(
        image_bytes=sample_png_bytes,
        original_filename="prop_sheet.png",
        vision_model="gemini-3.7-flash",
        user_id="local_dev_user",
    )

    assert len(items) == 1
    assert items[0]["label"] == "Vintage Brass Table Lamp"
    assert items[0]["category"] == "lighting"
    assert items[0]["is_upscaled"] is False

    saved_items = db_manager.list_prop_items(user_id="local_dev_user")
    assert len(saved_items) == 1
    assert saved_items[0]["label"] == "Vintage Brass Table Lamp"


def test_prop_service_single_upload_mocked(
    db_manager: FirestoreManager,
    sample_png_bytes: bytes,
) -> None:
    """Verify `upload_single_prop` extracts material metadata and persists item details."""
    mock_client = make_mock_interactions_client(
        text=json.dumps({
            "material_finish": "Brushed anodized aluminum, matte rubber accents",
            "color_palette": ["#111111", "#a1a1aa"],
            "placement_hint": "Desk, tabletop, or handheld",
            "scale_preset": "small",
            "details": "Minimalist portable smart speaker with metallic mesh grille",
        })
    )
    mock_storage = MagicMock(spec=StorageService)
    mock_storage.upload_bytes.side_effect = lambda *args, **kw: f"mock/{kw.get('filename', 'test.png')}"
    mock_storage.get_signed_download_url.side_effect = lambda p: f"http://mock-storage/{p}"

    prop_service = PropService(
        db_manager=db_manager,
        storage_service=mock_storage,
        api_key="dummy_key",
        vision_model="gemini-3.7-flash",
        imagen_model="gemini-3.1-flash-image",
        client=mock_client,
    )

    item = prop_service.upload_single_prop(
        image_bytes=sample_png_bytes,
        filename="smart_speaker.png",
        category="tech",
        vision_model="gemini-3.7-flash",
        user_id="local_dev_user",
    )

    assert item["label"] == "Smart Speaker"
    assert item["category"] == "tech"
    assert item["extracted_details"]["scale_preset"] == "small"
    assert len(item["extracted_details"]["color_palette"]) == 2
