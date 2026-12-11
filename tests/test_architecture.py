"""Architecture and repository hygiene tests.

Reading order:
1. Synchronous service/API invariant (`test_no_async_def_in_services_and_api`).
2. Service composition DAG check (`test_service_composition_unidirectional_dag`).
3. Frontend build freshness helper check (`test_frontend_build_freshness_detects_missing_fresh_and_stale_output`).
"""

import ast
import os
import subprocess
from pathlib import Path

from app.db.database import FirestoreManager
from app.services.export_service import ExportService
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.services.storage_service import StorageService
from app.services.vision_service import VisionService
from app.services.wardrobe_service import WardrobeService
from app.utils.telemetry import TelemetryLogger
from fakes import FakeFirestoreClient, make_mock_interactions_client


def test_no_async_def_in_services_and_api() -> None:
    """Assert that no `async def` definitions exist in `src/app/services/` or `src/app/api/`."""
    root_dir = Path(__file__).resolve().parents[1] / "src" / "app"
    target_dirs = [root_dir / "services", root_dir / "api"]

    async_defs = []
    for target_dir in target_dirs:
        for py_file in target_dir.glob("*.py"):
            with open(py_file, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    async_defs.append(f"{py_file.name}:{node.lineno} -> async def {node.name}")

    assert len(async_defs) == 0, f"Found unexpected async def statements: {async_defs}"


def test_service_composition_unidirectional_dag(
    fake_firestore: FakeFirestoreClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
) -> None:
    """Validate that core services compose cleanly without circular references."""
    fake_gemini_client = make_mock_interactions_client(
        text='{"master_prompt": "Editorial fashion shoot", "narrative": "A high fashion scene", "categories": {}}'
    )
    telemetry = TelemetryLogger(db=fake_firestore, component="test")

    image_generator = ImageGenerator(
        client=fake_gemini_client,
        default_model="gemini-3.1-flash-image",
        telemetry=telemetry,
    )
    vision_service = VisionService(
        api_key="fake-key",
        client=fake_gemini_client,
        telemetry=telemetry,
    )
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        client=fake_gemini_client,
        image_generator=image_generator,
        telemetry=telemetry,
    )
    assert not hasattr(wardrobe_service, "set_generation_service")

    generation_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        api_key="fake-key",
        client=fake_gemini_client,
        image_generator=image_generator,
        wardrobe_service=wardrobe_service,
        telemetry=telemetry,
    )
    export_service = ExportService(
        db_manager=db_manager,
        storage_service=storage_service,
        image_generator=image_generator,
    )

    assert generation_service.wardrobe_service is wardrobe_service
    assert export_service.db is db_manager
    assert export_service.storage_service is storage_service
    assert export_service.image_generator is image_generator


def test_frontend_build_freshness_detects_missing_fresh_and_stale_output(tmp_path: Path) -> None:
    """Verify `scripts/frontend_needs_build.sh` detects missing, fresh, and stale dist builds."""
    frontend = tmp_path / "src" / "frontend"
    source = frontend / "src" / "App.jsx"
    output = frontend / "dist" / "index.html"
    source.parent.mkdir(parents=True)
    source.write_text("source")
    helper = Path(__file__).resolve().parents[1] / "scripts" / "frontend_needs_build.sh"

    def needs_build() -> int:
        return subprocess.run([str(helper)], cwd=tmp_path, check=False).returncode

    assert needs_build() == 0
    output.parent.mkdir()
    output.write_text("built")
    os.utime(source, (1, 1))
    os.utime(output, (2, 2))
    assert needs_build() == 1
    os.utime(source, (3, 3))
    assert needs_build() == 0
