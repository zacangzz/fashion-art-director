"""FirestoreManager persistence, lineage, pagination, and CRUD tests.

Reading order:
1. Moodboard, generation lineage, cost accumulation, and user isolation tests.
2. Wardrobe, props, background reference, and assignment CRUD tests.
3. Pagination, Pydantic serialization, and user management tests.
"""

from app.db.database import FirestoreManager
from app.schemas.domain import PromptConflict, TagChip
from app.services.storage_service import StorageService


def test_firestore_moodboard_crud(db_manager: FirestoreManager) -> None:
    """Verify moodboard creation and incremental cost/token updates."""
    user_id = "user_1"
    mb_id = "mb_test_100"
    created = db_manager.create_moodboard(user_id, mb_id, ["path1.png", "path2.png"])
    assert created["id"] == mb_id
    assert created["user_id"] == user_id
    assert created["cost_usd"] == 0.0

    db_manager.add_moodboard_cost(mb_id, cost_usd=0.05, tokens=150)
    fetched = db_manager.get_moodboard(mb_id)
    assert fetched is not None
    assert fetched["cost_usd"] == 0.05
    assert fetched["tokens"] == 150
    assert fetched["accumulated_cost_usd"] == 0.05


def test_firestore_generation_lineage_precomputation(db_manager: FirestoreManager) -> None:
    """Verify parent-child generation cost accumulation and lineage resolution."""
    user_id = "user_1"
    parent = db_manager.create_generation(
        user_id,
        {
            "id": "gen_parent",
            "is_baseline": True,
            "seed": 42,
            "master_image_path": "user_1/generations/parent.png",
            "cost_usd": 0.05,
            "tokens": 100,
        },
    )
    assert parent["accumulated_cost_usd"] == 0.05
    assert parent["accumulated_tokens"] == 100

    child = db_manager.create_generation(
        user_id,
        {
            "id": "gen_child",
            "parent_id": "gen_parent",
            "seed": 43,
            "master_image_path": "user_1/generations/child.png",
            "cost_usd": 0.03,
            "tokens": 50,
        },
    )
    assert child["accumulated_cost_usd"] == 0.08
    assert child["accumulated_tokens"] == 150

    lineage = db_manager.get_lineage("gen_child")
    assert lineage["root_id"] == "gen_parent"
    assert len(lineage["ancestors"]) == 1
    assert lineage["ancestors"][0]["id"] == "gen_parent"


def test_lineage_cost_accumulation(db_manager: FirestoreManager) -> None:
    """Verify multi-hop generation lineage accumulates USD, SGD, and token totals."""
    base_gen = {
        "id": "gen_base_01",
        "parent_id": None,
        "moodboard_id": None,
        "is_baseline": True,
        "cost_usd": 0.04,
        "tokens": 1500,
        "master_image_path": "/tmp/base.png",
    }
    db_manager.create_generation(user_id="local_dev_user", gen_data=base_gen)

    child_1 = {
        "id": "gen_child_01",
        "parent_id": "gen_base_01",
        "moodboard_id": None,
        "is_baseline": False,
        "cost_usd": 0.04,
        "tokens": 1600,
        "master_image_path": "/tmp/child1.png",
    }
    db_manager.create_generation(user_id="local_dev_user", gen_data=child_1)

    rec_child_1 = db_manager.get_generation("gen_child_01")
    assert rec_child_1["accumulated_cost_usd"] == 0.08
    assert rec_child_1["accumulated_cost_sgd"] > 0
    assert rec_child_1["accumulated_tokens"] == 3100

    child_2 = {
        "id": "gen_child_02",
        "parent_id": "gen_child_01",
        "moodboard_id": None,
        "is_baseline": False,
        "cost_usd": 0.04,
        "tokens": 1700,
        "master_image_path": "/tmp/child2.png",
    }
    db_manager.create_generation(user_id="local_dev_user", gen_data=child_2)

    rec_child_2 = db_manager.get_generation("gen_child_02")
    assert rec_child_2["accumulated_cost_usd"] == 0.12
    assert rec_child_2["accumulated_tokens"] == 4800


def test_database_model_name_field(db_manager: FirestoreManager) -> None:
    """Verify database schema persists `model_name` on generation records."""
    gen_id = "test_gen_model_1"
    record = {
        "id": gen_id,
        "parent_id": None,
        "moodboard_id": "mb_123",
        "is_baseline": True,
        "created_at": "2026-08-28T00:00:00Z",
        "schema_json": {"test": "data", "model_name": "gemini-3.1-flash-lite-image"},
        "compiled_prompt": "prompt",
        "negative_prompt": "neg",
        "seed": 12345,
        "master_image_path": "/tmp/test.png",
        "aspect_ratio": "1:1",
        "resolution_width": 1024,
        "resolution_height": 1024,
        "model_name": "gemini-3.1-flash-lite-image",
    }
    db_manager.create_generation(user_id="local_dev_user", gen_data=record)

    saved = db_manager.get_generation(gen_id)
    assert saved is not None
    assert saved["model_name"] == "gemini-3.1-flash-lite-image"


def test_firestore_user_isolation(db_manager: FirestoreManager) -> None:
    """Verify `list_generations` scopes results strictly to the requested user."""
    db_manager.create_generation(
        "user_A",
        {"id": "gen_A", "seed": 1, "master_image_path": "pathA.png", "created_at": "2026-09-01T10:00:00Z"},
    )
    db_manager.create_generation(
        "user_B",
        {"id": "gen_B", "seed": 2, "master_image_path": "pathB.png", "created_at": "2026-09-01T11:00:00Z"},
    )

    user_a_gens = db_manager.list_generations("user_A")
    user_b_gens = db_manager.list_generations("user_B")

    assert len(user_a_gens) == 1
    assert user_a_gens[0]["id"] == "gen_A"
    assert len(user_b_gens) == 1
    assert user_b_gens[0]["id"] == "gen_B"


def test_firestore_background_references_crud(db_manager: FirestoreManager) -> None:
    """Verify background reference creation, fetch, listing, and soft delete."""
    user_id = "test_user_bg_1"
    bg_data = {
        "id": "bg_test_001",
        "original_filename": "modern_arch.png",
        "image_path": f"{user_id}/backgrounds/bg_test_001.png",
        "thumbnail_path": f"{user_id}/backgrounds/bg_test_001_thumb.png",
        "aspect_ratio": "16:9",
        "tags": ["architectural", "exterior"],
    }
    created = db_manager.create_background_reference(user_id=user_id, bg_data=bg_data)
    assert created["id"] == "bg_test_001"
    assert created["image_url"].startswith(f"/api/images/{user_id}/backgrounds/bg_test_001.png?")
    assert "sig=" in created["image_url"]
    assert created["thumbnail_url"].startswith(f"/api/images/{user_id}/backgrounds/bg_test_001_thumb.png?")

    fetched = db_manager.get_background_reference("bg_test_001")
    assert fetched is not None
    assert fetched["original_filename"] == "modern_arch.png"
    assert fetched["aspect_ratio"] == "16:9"

    items = db_manager.list_background_references(user_id=user_id)
    assert len(items) == 1
    assert items[0]["id"] == "bg_test_001"

    assert db_manager.delete_background_reference(user_id=user_id, bg_id="bg_test_001") is True
    assert db_manager.get_background_reference("bg_test_001") is None
    assert len(db_manager.list_background_references(user_id=user_id)) == 0


def test_firestore_wardrobe_soft_delete(db_manager: FirestoreManager) -> None:
    """Verify soft-deleted wardrobe items are excluded from get and list queries."""
    user_id = "user_1"
    item = db_manager.create_wardrobe_item(
        user_id,
        {
            "id": "wardrobe_1",
            "source_image_path": "source.png",
            "label": "Silk Blouse",
            "cropped_image_path": "crop.png",
        },
    )
    assert item["id"] == "wardrobe_1"
    assert len(db_manager.list_wardrobe_items(user_id)) == 1

    deleted = db_manager.delete_wardrobe_item("wardrobe_1")
    assert deleted is not None
    assert len(db_manager.list_wardrobe_items(user_id)) == 0
    assert db_manager.get_wardrobe_item("wardrobe_1") is None


def test_wardrobe_db_crud(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify wardrobe item and composition assignment CRUD and soft delete."""
    item_rel = storage_service.upload_bytes("local_dev_user", "wardrobe/crops", "crop1.png", sample_png_bytes, "image/png")
    source_rel = storage_service.upload_bytes("local_dev_user", "wardrobe/sources", "source1.png", sample_png_bytes, "image/png")

    item_data = {
        "id": "wd_test_01",
        "source_image_path": source_rel,
        "label": "Classic Blue Blazer",
        "category": "outerwear",
        "cropped_image_path": item_rel,
        "bbox_json": [0.1, 0.1, 0.6, 0.6],
        "created_at": "2026-08-25T10:00:00Z",
    }
    db_manager.create_wardrobe_item(user_id="local_dev_user", item_data=item_data)

    fetched = db_manager.get_wardrobe_item("wd_test_01")
    assert fetched is not None
    assert fetched["label"] == "Classic Blue Blazer"
    assert fetched["category"] == "outerwear"
    assert fetched["bbox"] == [0.1, 0.1, 0.6, 0.6]

    items = db_manager.list_wardrobe_items(user_id="local_dev_user")
    assert len(items) == 1
    assert items[0]["id"] == "wd_test_01"

    asgn_data = {
        "id": "asgn_01",
        "generation_id": "gen_test_01",
        "wardrobe_item_id": "wd_test_01",
        "pin_number": 1,
        "drop_position": {"x": 0.5, "y": 0.4},
        "target_description": "jacket region",
        "region_bbox": [0.1, 0.2, 0.5, 0.8],
    }
    db_manager.create_composition_assignment(user_id="local_dev_user", assignment_data=asgn_data)

    assignments = db_manager.list_composition_assignments("gen_test_01")
    assert len(assignments) == 1
    assert assignments[0]["pin_number"] == 1
    assert assignments[0]["wardrobe_label"] == "Classic Blue Blazer"
    assert assignments[0]["drop_position"] == {"x": 0.5, "y": 0.4}

    deleted = db_manager.delete_wardrobe_item("wd_test_01")
    assert bool(deleted) is True
    assert db_manager.get_wardrobe_item("wd_test_01") is None
    assert len(db_manager.list_wardrobe_items(user_id="local_dev_user")) == 0


def test_prop_db_crud(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    sample_png_bytes: bytes,
) -> None:
    """Verify prop item CRUD, assignment hydration, and cascade soft delete."""
    item_rel = storage_service.upload_bytes("local_dev_user", "props/crops", "prop_crop1.png", sample_png_bytes, "image/png")
    source_rel = storage_service.upload_bytes("local_dev_user", "props/sources", "prop_source1.png", sample_png_bytes, "image/png")

    item_data = {
        "id": "prop_test_01",
        "source_image_path": source_rel,
        "label": "Nordic Ceramic Vase",
        "category": "decor",
        "cropped_image_path": item_rel,
        "bbox_json": [0.1, 0.1, 0.6, 0.6],
        "created_at": "2026-09-05T10:00:00Z",
        "scale_preset": "medium",
    }
    db_manager.create_prop_item(user_id="local_dev_user", item_data=item_data)

    fetched = db_manager.get_prop_item("prop_test_01")
    assert fetched is not None
    assert fetched["label"] == "Nordic Ceramic Vase"
    assert fetched["category"] == "decor"
    assert fetched["bbox"] == [0.1, 0.1, 0.6, 0.6]

    items = db_manager.list_prop_items(user_id="local_dev_user")
    assert len(items) == 1
    assert items[0]["id"] == "prop_test_01"

    asgn_data = {
        "id": "prop_asgn_01",
        "generation_id": "gen_test_01",
        "prop_item_id": "prop_test_01",
        "pin_number": 1,
        "bounding_box": {"ymin": 0.4, "xmin": 0.4, "ymax": 0.6, "xmax": 0.6},
        "scale_preset": "medium",
        "scale_factor": 0.3,
        "notes": "place on marble coffee table",
    }
    db_manager.create_prop_assignment(user_id="local_dev_user", assignment_data=asgn_data)

    assignments = db_manager.list_prop_assignments("gen_test_01")
    assert len(assignments) == 1
    assert assignments[0]["pin_number"] == 1
    assert assignments[0]["prop_label"] == "Nordic Ceramic Vase"
    assert assignments[0]["bounding_box"]["ymin"] == 0.4

    deleted = db_manager.delete_prop_item("prop_test_01")
    assert bool(deleted) is True
    assert db_manager.get_prop_item("prop_test_01") is None
    assert len(db_manager.list_prop_items(user_id="local_dev_user")) == 0
    assert len(db_manager.list_prop_assignments("gen_test_01")) == 0


def test_firestore_composition_assignment_resolution(db_manager: FirestoreManager) -> None:
    """Verify composition assignments resolve linked wardrobe label and crop path."""
    user_id = "user_1"
    db_manager.create_wardrobe_item(
        user_id,
        {
            "id": "w_item_1",
            "source_image_path": "source.png",
            "label": "Velvet Blazer",
            "cropped_image_path": "user_1/wardrobe/items/crop_1.png",
        },
    )
    db_manager.create_composition_assignment(
        user_id,
        {
            "id": "ca_1",
            "generation_id": "gen_100",
            "wardrobe_item_id": "w_item_1",
            "pin_number": 1,
            "drop_position": {"x": 0.5, "y": 0.5},
            "target_description": "Wear the blazer",
        },
    )

    assignments = db_manager.list_composition_assignments("gen_100")
    assert len(assignments) == 1
    assert assignments[0]["wardrobe_label"] == "Velvet Blazer"
    assert assignments[0]["cropped_image_path"] == "user_1/wardrobe/items/crop_1.png"
    assert assignments[0]["pin_number"] == 1


def test_tables_summary_and_pagination(db_manager: FirestoreManager) -> None:
    """Verify table row counts and cursor-based record pagination."""
    user_id = "user_1"
    for i in range(15):
        db_manager.create_generation(
            user_id,
            {"id": f"gen_page_{i}", "seed": i, "master_image_path": f"p_{i}.png"},
        )

    summary = db_manager.get_tables_summary()
    assert "generations" in summary
    assert summary["generations"]["row_count"] == 15

    p1 = db_manager.get_table_records("generations", limit=10)
    assert len(p1["rows"]) == 10
    assert p1["next_cursor"] is not None

    p2 = db_manager.get_table_records("generations", limit=10, start_after_id=p1["next_cursor"])
    assert len(p2["rows"]) == 5
    assert p2["next_cursor"] is None


def test_firestore_pydantic_serialization(db_manager: FirestoreManager) -> None:
    """Verify nested Pydantic models inside `schema_json` serialize cleanly to dicts."""
    chip = TagChip(
        id="tag_camera_optics_9eafce",
        category="camera_optics",
        label="28mm wide-angle lens",
        enabled=True,
        locked=False,
        isCustom=False,
    )
    conflict = PromptConflict(
        id="conf_1",
        severity="warning",
        conflicting_elements=["28mm wide-angle lens", "50mm telephoto"],
        categories=["camera_optics"],
        explanation="Lens focal length mismatch",
        recommendation="Pick one focal length",
    )

    gen = db_manager.create_generation(
        "user_pydantic",
        {
            "id": "gen_pydantic_1",
            "seed": 999,
            "master_image_path": "path.png",
            "schema_json": {
                "categories": {
                    "camera_optics": [chip],
                },
                "conflicts": [conflict],
            },
        },
    )
    assert gen["id"] == "gen_pydantic_1"
    fetched = db_manager.get_generation("gen_pydantic_1")
    assert fetched is not None
    assert fetched["schema_json"]["categories"]["camera_optics"][0]["label"] == "28mm wide-angle lens"
    assert fetched["schema_json"]["conflicts"][0]["explanation"] == "Lens focal length mismatch"


def test_firestore_user_management(db_manager: FirestoreManager) -> None:
    """Verify invite, login activation, admin bootstrap, spend tracking, and deletion."""
    invite = db_manager.create_user_invite("designer@fashion.com", role="user", invited_by="admin_1")
    assert invite["email"] == "designer@fashion.com"
    assert invite["status"] == "pending_invite"
    assert invite["role"] == "user"

    found = db_manager.get_user_by_email("designer@fashion.com")
    assert found is not None
    assert found["id"] == invite["id"]

    activated = db_manager.activate_user_on_login(
        uid="firebase_uid_123",
        email="designer@fashion.com",
        display_name="Fashion Designer",
        photo_url="https://example.com/avatar.jpg",
    )
    assert activated["id"] == "firebase_uid_123"
    assert activated["status"] == "approved"
    assert activated["role"] == "user"
    assert activated["display_name"] == "Fashion Designer"

    admin_user = db_manager.activate_user_on_login(
        uid="admin_uid_999",
        email="chief@director.com",
        display_name="Chief Director",
        is_bootstrap_admin=True,
    )
    assert admin_user["id"] == "admin_uid_999"
    assert admin_user["role"] == "admin"
    assert admin_user["status"] == "approved"

    assert len(db_manager.list_users()) >= 2

    updated = db_manager.update_user_status("firebase_uid_123", status="disabled")
    assert updated["status"] == "disabled"

    db_manager.add_user_spend("firebase_uid_123", cost_usd=0.25, tokens=500)
    user_after_spend = db_manager.get_user("firebase_uid_123")
    assert user_after_spend["total_spend_usd"] == 0.25
    assert user_after_spend["total_tokens"] == 500

    assert db_manager.delete_user("firebase_uid_123") is True
    assert db_manager.get_user("firebase_uid_123") is None
