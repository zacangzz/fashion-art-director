"""Shared pytest configuration, environment setup, and isolation fixtures.

Reading order:
1. Test environment initialization (`GCP_PROJECT_ID`, `GCS_BUCKET`, `ENVIRONMENT`, `GEMINI_API_KEY`).
2. Autouse isolation fixture (`reset_app_state`).
3. Reusable database, storage, media, and FastAPI client fixtures.
"""

import os
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.database import FirestoreManager
from app.dependencies import get_db_manager, get_storage_service
from app.main import app
from app.services.storage_service import StorageService
from fakes import FakeBucket, FakeFirestoreClient, make_png_bytes

os.environ["GCP_PROJECT_ID"] = "test-studio-project"
os.environ["GCS_BUCKET"] = "test-studio-bucket"
os.environ["ENVIRONMENT"] = "local"
os.environ["GEMINI_API_KEY"] = "fake-test-key-for-unit-tests"

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def reset_app_state() -> Iterator[None]:
    """Ensure FastAPI dependency overrides never leak across tests."""
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def fake_firestore() -> FakeFirestoreClient:
    """Provide a fresh in-memory Firestore client per test."""
    return FakeFirestoreClient()


@pytest.fixture
def db_manager(fake_firestore: FakeFirestoreClient) -> FirestoreManager:
    """Provide a `FirestoreManager` backed by `FakeFirestoreClient`."""
    return FirestoreManager(fake_firestore)


@pytest.fixture
def fake_bucket() -> FakeBucket:
    """Provide a fresh in-memory GCS bucket double."""
    return FakeBucket()


@pytest.fixture
def storage_service(tmp_path: Path, fake_bucket: FakeBucket) -> StorageService:
    """Provide a local `StorageService` isolated inside `tmp_path`."""
    return StorageService(
        bucket=fake_bucket,
        environment="local",
        storage_dir=str(tmp_path / "storage"),
    )


@pytest.fixture
def api_client(
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> Iterator[TestClient]:
    """Provide a `TestClient` with isolated fake Firestore and temporary local storage."""
    app.dependency_overrides[get_db_manager] = lambda: db_manager
    app.dependency_overrides[get_storage_service] = lambda: storage_service
    with TestClient(app) as client:
        yield client


@pytest.fixture
def sample_png_bytes() -> bytes:
    """Provide a standard 200x200 RGB PNG payload for tests."""
    return make_png_bytes(200, 200)
