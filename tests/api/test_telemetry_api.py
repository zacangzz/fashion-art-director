"""Telemetry observability API endpoint tests.

Reading order:
1. Seeded telemetry fixture (`telemetry_client`).
2. Stats, runs, events, trace, logs, and database explorer endpoint tests.
"""

from typing import Tuple

import pytest
from fastapi.testclient import TestClient

from app.db.database import FirestoreManager
from app.utils.telemetry import TelemetryLogger, shutdown_telemetry_executor
from fakes import FakeFirestoreClient


@pytest.fixture
def telemetry_client(
    api_client: TestClient,
    db_manager: FirestoreManager,
    fake_firestore: FakeFirestoreClient,
) -> Tuple[TestClient, FirestoreManager, FakeFirestoreClient]:
    """Seed a sample telemetry event and flush executor writes before endpoint tests."""
    logger = TelemetryLogger(db=fake_firestore, component="generation")
    logger.record_event(
        event="baseline_generation",
        request_id="req_test_100",
        component="generation",
        status="success",
        duration_ms=450.0,
        cost_usd=0.04,
        tokens=1500,
        model="gemini-3.1-flash-image",
        prompts={"user_prompt": "Editorial fashion photography"},
        outputs={"image_urls": ["/api/images/test_gen.png"]},
    )
    shutdown_telemetry_executor(wait=True)
    return api_client, db_manager, fake_firestore


def test_telemetry_stats_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/stats` returns aggregated event counts and costs."""
    client, _, _ = telemetry_client
    res = client.get("/api/telemetry/stats")
    assert res.status_code == 200
    data = res.json()
    assert "total_events" in data
    assert "success_rate" in data
    assert "total_cost_usd" in data
    assert "components" in data
    assert data["total_events"] >= 1
    assert data["total_cost_usd"] == 0.04


def test_telemetry_runs_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/runs` returns grouped runs with signed output image URLs."""
    client, _, _ = telemetry_client
    res = client.get("/api/telemetry/runs?limit=10&offset=0")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 1
    assert len(data["runs"]) >= 1
    run = data["runs"][0]
    assert run["request_id"] == "req_test_100"
    assert run["status"] == "success"
    assert any(u.startswith("/api/images/test_gen.png?") for u in run["output_images"])
    assert run["prompt"] == "Editorial fashion photography"


def test_telemetry_events_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/events` filters structured audit events by component."""
    client, _, _ = telemetry_client
    res = client.get("/api/telemetry/events?component=generation")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 1
    assert len(data["events"]) >= 1
    assert data["events"][0]["event"] == "baseline_generation"


def test_telemetry_request_trace_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/events/{request_id}` returns trace events for a request."""
    client, _, _ = telemetry_client
    res = client.get("/api/telemetry/events/req_test_100")
    assert res.status_code == 200
    trace = res.json()
    assert len(trace) >= 1
    assert trace[0]["request_id"] == "req_test_100"


def test_telemetry_system_logs_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/logs` returns buffered system log lines."""
    client, _, _ = telemetry_client
    res = client.get("/api/telemetry/logs?lines=50")
    assert res.status_code == 200
    data = res.json()
    assert data["total_lines"] >= 1
    assert len(data["logs"]) >= 1


def test_telemetry_db_summary_and_records_endpoint(
    telemetry_client: Tuple[TestClient, FirestoreManager, FakeFirestoreClient],
) -> None:
    """Verify `/api/telemetry/db/*` returns summary counts, paginated rows, and 400 on unknown tables."""
    client, db_manager, _ = telemetry_client
    db_manager.create_generation(
        user_id="local_dev_user",
        gen_data={
            "id": "gen_rec_1",
            "prompt": "Vogue editorial",
            "cost_usd": 0.04,
            "tokens": 500,
        },
    )

    res_summary = client.get("/api/telemetry/db/summary")
    assert res_summary.status_code == 200
    summary = res_summary.json()["tables"]
    assert "generations" in summary
    assert summary["generations"]["row_count"] >= 1

    res_records = client.get("/api/telemetry/db/generations?limit=10&offset=0")
    assert res_records.status_code == 200
    records = res_records.json()
    assert records["table"] == "generations"
    assert len(records["rows"]) >= 1
    assert records["rows"][0]["id"] == "gen_rec_1"

    res_invalid = client.get("/api/telemetry/db/unknown_secret_table")
    assert res_invalid.status_code == 400
