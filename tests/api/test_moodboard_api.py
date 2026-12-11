"""Moodboard analysis, baseline generation, and conflict-check API route tests.

Reading order:
1. Input validation error tests for `/api/moodboard/analyze`.
2. Image/PDF moodboard analysis and combined `/api/moodboard/analyze-and-baselines` tests.
3. Baseline generation and prompt conflict detection endpoint tests.
"""

import io
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.dependencies import get_generation_service, get_vision_service
from app.main import app


def test_analyze_moodboard_no_files(api_client: TestClient) -> None:
    """Verify missing files on `/api/moodboard/analyze` returns 400 or 422."""
    response = api_client.post("/api/moodboard/analyze")
    assert response.status_code in (422, 400)


def test_analyze_moodboard_too_many_files(api_client: TestClient) -> None:
    """Verify uploading more than 5 moodboard files is rejected with 400."""
    files = [("files", (f"img_{i}.png", b"fake_bytes", "image/png")) for i in range(6)]
    response = api_client.post("/api/moodboard/analyze", files=files)
    assert response.status_code == 400
    assert "Between 1 and 5 files" in response.json()["detail"]


def test_analyze_moodboard_invalid_mime_type(api_client: TestClient) -> None:
    """Verify unsupported file types are rejected with 400."""
    files = [("files", ("doc.txt", b"hello world", "text/plain"))]
    response = api_client.post("/api/moodboard/analyze", files=files)
    assert response.status_code == 400
    assert "Unsupported" in response.json()["detail"]


def test_analyze_moodboard_pdf_success(api_client: TestClient) -> None:
    """Verify PDF moodboard uploads succeed and return extracted chips."""
    mock_vision = MagicMock()
    mock_vision.extract_tag_studio_state.return_value = {
        "master_prompt": "Editorial PDF scene",
        "narrative": "A high-fashion scene from PDF",
        "categories": {
            "mood_era": [
                {"id": "chip_1", "category": "mood_era", "label": "editorial", "weight": 1.0, "enabled": True, "locked": False}
            ]
        },
    }
    app.dependency_overrides[get_vision_service] = lambda: mock_vision

    files = [("files", ("moodboard.pdf", b"%PDF-1.5 fake pdf content", "application/pdf"))]
    response = api_client.post("/api/moodboard/analyze", files=files)
    assert response.status_code == 200
    data = response.json()
    assert data["moodboard_id"].startswith("mb_")
    assert data["master_prompt"] == "Editorial PDF scene"
    assert len(data["extracted_chips"]) == 1
    assert data["extracted_chips"][0]["label"] == "editorial"


def test_analyze_moodboard_success(api_client: TestClient) -> None:
    """Verify JPEG moodboard upload returns narrative and structured categories."""
    mock_vision = MagicMock()
    mock_vision.extract_tag_studio_state.return_value = {
        "master_prompt": "Cinematic golden hour scene",
        "narrative": "A cinematic high fashion shot",
        "categories": {
            "mood_era": [{"id": "chip_1", "category": "mood_era", "label": "cinematic", "weight": 1.0, "enabled": True, "locked": False}],
            "lighting": [{"id": "chip_2", "category": "lighting", "label": "golden hour", "weight": 1.0, "enabled": True, "locked": False}],
        },
    }
    app.dependency_overrides[get_vision_service] = lambda: mock_vision

    files = [("files", ("sample.jpg", b"\xff\xd8fakejpeg", "image/jpeg"))]
    response = api_client.post("/api/moodboard/analyze", files=files)
    assert response.status_code == 200
    data = response.json()
    assert data["narrative"] == "A cinematic high fashion shot"
    assert "mood_era" in data["categories"]
    assert "lighting" in data["categories"]


def test_generate_baselines_api(api_client: TestClient) -> None:
    """Verify `/api/moodboard/generate-baselines` returns 4 baseline candidates."""
    mock_gen_service = MagicMock()
    mock_gen_service.generate_4_baselines.return_value = [
        {
            "id": f"gen_{i}",
            "seed": 1000 + i,
            "image_url": f"/api/images/gen_{i}_master.png",
            "created_at": "2026-08-25T10:00:00Z",
            "aspect_ratio": "1.8:1",
            "resolution": {"width": 1800, "height": 1000},
            "compiled_prompt": "Prompt for gen",
            "temperature": 1.0,
        }
        for i in range(4)
    ]
    app.dependency_overrides[get_generation_service] = lambda: mock_gen_service

    payload = {
        "moodboard_id": "mb_12345",
        "master_prompt": "A test prompt",
        "narrative": "A test narrative",
        "categories": {},
    }
    response = api_client.post("/api/moodboard/generate-baselines", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert len(data["baselines"]) == 4
    assert data["baselines"][0]["id"] == "gen_0"


def test_analyze_and_baselines_endpoint(api_client: TestClient) -> None:
    """Verify `/api/moodboard/analyze-and-baselines` runs analysis and returns 4 baselines."""
    mock_vision = MagicMock()
    mock_vision.extract_tag_studio_state.return_value = {
        "narrative": "A test editorial scene.",
        "categories": {
            "subject_details": [
                {"id": "t1", "category": "subject_details", "label": "model", "enabled": True, "locked": False, "weight": 1.0, "isCustom": False}
            ]
        },
    }
    mock_gen = MagicMock()
    mock_gen.generate_4_baselines.return_value = [
        {"id": "gen_base_01", "seed": 111, "image_url": "/api/images/gen_base_01.png", "created_at": "2026-08-24T00:00:00Z"},
        {"id": "gen_base_02", "seed": 222, "image_url": "/api/images/gen_base_02.png", "created_at": "2026-08-24T00:00:00Z"},
        {"id": "gen_base_03", "seed": 333, "image_url": "/api/images/gen_base_03.png", "created_at": "2026-08-24T00:00:00Z"},
        {"id": "gen_base_04", "seed": 444, "image_url": "/api/images/gen_base_04.png", "created_at": "2026-08-24T00:00:00Z"},
    ]

    app.dependency_overrides[get_vision_service] = lambda: mock_vision
    app.dependency_overrides[get_generation_service] = lambda: mock_gen

    file_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR..."
    files = [("files", ("test.png", io.BytesIO(file_content), "image/png"))]

    response = api_client.post("/api/moodboard/analyze-and-baselines", files=files)
    assert response.status_code == 200
    data = response.json()
    assert "moodboard_id" in data
    assert data["narrative"] == "A test editorial scene."
    assert "subject_details" in data["categories"]
    assert len(data["baselines"]) == 4
    assert data["baselines"][0]["seed"] == 111


def test_check_conflicts_endpoint_success(api_client: TestClient) -> None:
    """Verify `/api/moodboard/check-conflicts` returns detected prompt conflicts."""
    mock_vision = MagicMock()
    mock_vision.check_prompt_conflicts.return_value = [
        {
            "id": "conflict_1",
            "severity": "warning",
            "conflicting_elements": ["harsh afternoon sunlight", "soft studio strobe"],
            "categories": ["lighting"],
            "explanation": "Contradictory lighting setups.",
            "recommendation": "Use single lighting source.",
        }
    ]
    app.dependency_overrides[get_vision_service] = lambda: mock_vision

    payload = {
        "master_prompt": "A model standing under harsh afternoon sunlight in soft studio strobe setup.",
        "narrative": "Studio portrait",
        "categories": {
            "lighting": [{"label": "harsh afternoon sunlight"}, {"label": "soft studio strobe"}]
        },
    }
    response = api_client.post("/api/moodboard/check-conflicts", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert len(data["conflicts"]) == 1
    assert data["conflicts"][0]["id"] == "conflict_1"
    assert data["conflicts"][0]["severity"] == "warning"
