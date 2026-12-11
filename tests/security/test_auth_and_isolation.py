"""Security regression tests for production auth, RBAC, IDOR isolation, and spend caps.

Reading order:
1. Shared service wiring and seeding helpers (`_wire_real_services`, `_seed_idor_fixtures`).
2. Production JWT validation and invite-hijack prevention tests.
3. Role/status gating and admin self-protection tests.
4. Cross-user IDOR isolation matrix across all resource endpoints.
5. Per-user daily spend cap (`429`) enforcement across all paid AI routes.
"""

from pathlib import Path
from typing import Dict, Tuple
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import FirestoreManager
from app.dependencies import (
    get_export_service,
    get_generation_service,
    get_image_generator,
    get_prop_service,
    get_vision_service,
    get_wardrobe_service,
)
from app.main import app
from app.services.export_service import ExportService
from app.services.generation_service import GenerationService
from app.services.image_generator import ImageGenerator
from app.services.prop_service import PropService
from app.services.storage_service import StorageService
from app.services.vision_service import VisionService
from app.services.wardrobe_service import WardrobeService
from fakes import make_mock_interactions_client


def _wire_real_services(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    tmp_path: Path,
    png_bytes: bytes,
) -> MagicMock:
    """Wire real domain services with a spy GenAI client and isolated temp storage."""
    genai_client = make_mock_interactions_client(png_bytes=png_bytes)
    storage_dir = str(tmp_path / "storage")
    audit_path = tmp_path / "vision_audit.jsonl"

    image_generator = ImageGenerator(client=genai_client)
    vision_service = VisionService(
        api_key="test-key",
        audit_path=audit_path,
        client=genai_client,
    )
    wardrobe_service = WardrobeService(
        db_manager=db_manager,
        storage_service=storage_service,
        storage_dir=storage_dir,
        api_key="test-key",
        client=genai_client,
        image_generator=image_generator,
    )
    prop_service = PropService(
        db_manager=db_manager,
        storage_service=storage_service,
        storage_dir=storage_dir,
        api_key="test-key",
        client=genai_client,
        image_generator=image_generator,
    )
    generation_service = GenerationService(
        db_manager=db_manager,
        storage_service=storage_service,
        storage_dir=storage_dir,
        api_key="test-key",
        wardrobe_service=wardrobe_service,
        prop_service=prop_service,
        vision_service=vision_service,
        client=genai_client,
        image_generator=image_generator,
    )
    export_service = ExportService(
        db_manager=db_manager,
        storage_service=storage_service,
        storage_dir=storage_dir,
        image_generator=image_generator,
    )

    app.dependency_overrides[get_image_generator] = lambda: image_generator
    app.dependency_overrides[get_vision_service] = lambda: vision_service
    app.dependency_overrides[get_wardrobe_service] = lambda: wardrobe_service
    app.dependency_overrides[get_prop_service] = lambda: prop_service
    app.dependency_overrides[get_generation_service] = lambda: generation_service
    app.dependency_overrides[get_export_service] = lambda: export_service
    return genai_client


def _seed_approved_user(db_manager: FirestoreManager, uid: str, email: str) -> None:
    """Create and approve a standard studio user in `db_manager`."""
    db_manager.activate_user_on_login(
        uid=uid,
        email=email,
        display_name=uid,
        is_bootstrap_admin=False,
    )
    db_manager.update_user_status(uid, status="approved", role="user")


def _seed_idor_fixtures(
    db_manager: FirestoreManager,
    storage_service: StorageService,
    png_bytes: bytes,
) -> Dict[str, str]:
    """Seed User A's private resources and User B's generation for IDOR tests."""
    _seed_approved_user(db_manager, "user_a", "user_a@studio.com")
    _seed_approved_user(db_manager, "user_b", "user_b@studio.com")

    mb_path = storage_service.upload_bytes("user_a", "moodboards", "mb_a.png", png_bytes, "image/png")
    db_manager.create_moodboard("user_a", "mb_a", [mb_path])

    gen_a_path = storage_service.upload_bytes("user_a", "generations", "gen_a.png", png_bytes, "image/png")
    db_manager.create_generation(
        "user_a",
        {
            "id": "gen_a",
            "moodboard_id": "mb_a",
            "is_baseline": True,
            "compiled_prompt": "User A editorial baseline",
            "aspect_ratio": "1:1",
            "seed": 111111,
            "master_image_path": gen_a_path,
        },
    )

    db_manager.create_conversation("user_a", "conv_a", baseline_generation_id="gen_a", moodboard_id="mb_a")

    bg_a_path = storage_service.upload_bytes("user_a", "backgrounds", "bg_a.png", png_bytes, "image/png")
    db_manager.create_background_reference(
        "user_a",
        {
            "id": "bg_a",
            "original_filename": "bg_a.png",
            "image_path": bg_a_path,
            "thumbnail_path": bg_a_path,
            "aspect_ratio": "1:1",
        },
    )

    wd_a_path = storage_service.upload_bytes("user_a", "wardrobe/crops", "wd_a.png", png_bytes, "image/png")
    db_manager.create_wardrobe_item(
        "user_a",
        {
            "id": "wd_a",
            "label": "User A Coat",
            "category": "outerwear",
            "cropped_image_path": wd_a_path,
            "upscaled_image_path": wd_a_path,
        },
    )

    prop_a_path = storage_service.upload_bytes("user_a", "props/crops", "prop_a.png", png_bytes, "image/png")
    db_manager.create_prop_item(
        "user_a",
        {
            "id": "prop_a",
            "label": "User A Vase",
            "category": "decor",
            "cropped_image_path": prop_a_path,
            "upscaled_image_path": prop_a_path,
        },
    )

    gen_b_path = storage_service.upload_bytes("user_b", "generations", "gen_b.png", png_bytes, "image/png")
    db_manager.create_generation(
        "user_b",
        {
            "id": "gen_b",
            "is_baseline": True,
            "compiled_prompt": "User B editorial baseline",
            "aspect_ratio": "1:1",
            "seed": 222222,
            "master_image_path": gen_b_path,
        },
    )

    return {
        "mb_a": "mb_a",
        "gen_a": "gen_a",
        "conv_a": "conv_a",
        "bg_a": "bg_a",
        "wd_a": "wd_a",
        "prop_a": "prop_a",
        "gen_b": "gen_b",
    }


def test_production_mode_rejects_missing_and_local_dev_tokens(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject missing, local-dev, and invalid JWT credentials with 401 in production."""
    monkeypatch.setattr(
        "app.auth.firebase_auth.get_settings",
        lambda: Settings(ENVIRONMENT="production", _env_file=None),
    )

    assert api_client.get("/api/history").status_code == 401
    assert api_client.get("/api/auth/me").status_code == 401

    dev_headers = {"Authorization": "Bearer local_dev_token"}
    assert api_client.get("/api/history", headers=dev_headers).status_code == 401
    assert api_client.get("/api/auth/me", headers=dev_headers).status_code == 401

    with patch("app.auth.firebase_auth.auth.verify_id_token", side_effect=ValueError("bad token")):
        res = api_client.get("/api/history", headers={"Authorization": "Bearer bad-jwt"})
        assert res.status_code == 401


def test_verify_id_token_called_without_check_revoked_and_blocks_unverified_invite_hijack(
    api_client: TestClient,
    db_manager: FirestoreManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify positional JWT verification and block unverified invite/admin hijacking."""
    monkeypatch.setattr(
        "app.auth.firebase_auth.get_settings",
        lambda: Settings(ENVIRONMENT="production", ADMIN_EMAILS="boss@studio.com", _env_file=None),
    )
    db_manager.create_user_invite(email="designer@studio.com", role="user", invited_by="boss@studio.com")

    claims_by_token: Dict[str, Dict[str, object]] = {
        "tok_designer_unverified": {
            "uid": "hijacker_designer_uid",
            "email": "designer@studio.com",
            "email_verified": False,
            "name": "Hijacker",
        },
        "tok_boss_unverified": {
            "uid": "hijacker_boss_uid",
            "email": "boss@studio.com",
            "email_verified": False,
            "name": "Fake Boss",
        },
        "tok_designer_verified": {
            "uid": "real_designer_uid",
            "email": "designer@studio.com",
            "email_verified": True,
            "name": "Real Designer",
        },
    }

    with patch(
        "app.auth.firebase_auth.auth.verify_id_token",
        side_effect=lambda tok: claims_by_token[tok],
    ) as mock_verify:
        for tok in ("tok_designer_unverified", "tok_boss_unverified"):
            headers = {"Authorization": f"Bearer {tok}"}
            me_res = api_client.get("/api/auth/me", headers=headers)
            assert me_res.status_code == 200
            me_data = me_res.json()
            assert me_data["status"] == "unauthorized"
            assert me_data["is_approved"] is False
            assert me_data["is_admin"] is False

            assert mock_verify.call_args.args == (tok,)
            assert mock_verify.call_args.kwargs == {}

            hist_res = api_client.get("/api/history", headers=headers)
            assert hist_res.status_code == 403

        verified_headers = {"Authorization": "Bearer tok_designer_verified"}
        me_verified = api_client.get("/api/auth/me", headers=verified_headers)
        assert me_verified.status_code == 200
        me_verified_data = me_verified.json()
        assert me_verified_data["status"] == "approved"
        assert me_verified_data["role"] == "user"
        assert me_verified_data["is_approved"] is True
        assert me_verified_data["is_admin"] is False

        hist_verified = api_client.get("/api/history", headers=verified_headers)
        assert hist_verified.status_code == 200


def test_role_status_gating_and_admin_self_protection(
    api_client: TestClient,
    db_manager: FirestoreManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify disabled/non-admin 403 gating and admin self-protection 400 checks."""
    db_manager.activate_user_on_login(
        uid="disabled_uid",
        email="disabled@studio.com",
        display_name="Disabled User",
        is_bootstrap_admin=False,
    )
    db_manager.update_user_status("disabled_uid", status="disabled", role="user")

    _seed_approved_user(db_manager, "regular_uid", "regular@studio.com")

    db_manager.activate_user_on_login(
        uid="admin_uid",
        email="admin@studio.com",
        display_name="Studio Admin",
        is_bootstrap_admin=True,
    )

    active_user: Dict[str, object] = {}
    monkeypatch.setattr("app.auth.firebase_auth.get_raw_user", lambda _req: dict(active_user))

    # 1. Disabled user -> 403 on protected routes
    active_user.update({"uid": "disabled_uid", "email": "disabled@studio.com", "is_anonymous": False})
    assert api_client.get("/api/history").status_code == 403

    # 2. Approved non-admin user -> 403 on admin routes
    active_user.update({"uid": "regular_uid", "email": "regular@studio.com", "is_anonymous": False})
    assert api_client.get("/api/auth/users").status_code == 403
    assert api_client.post("/api/auth/invite", json={"email": "invitee@studio.com", "role": "user"}).status_code == 403
    assert api_client.get("/api/telemetry/stats").status_code == 403
    assert api_client.get("/api/telemetry/db/summary").status_code == 403

    # 3. Admin self-protection -> 400 on self-disable, self-demote, self-delete
    active_user.update({"uid": "admin_uid", "email": "admin@studio.com", "is_anonymous": False})
    disable_self = api_client.patch("/api/auth/users/admin_uid/status", json={"status": "disabled"})
    assert disable_self.status_code == 400

    demote_self = api_client.patch("/api/auth/users/admin_uid/status", json={"role": "user"})
    assert demote_self.status_code == 400

    delete_self = api_client.delete("/api/auth/users/admin_uid")
    assert delete_self.status_code == 400


def test_cross_user_idor_isolation_matrix(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    tmp_path: Path,
    sample_png_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce cross-user isolation across every resource endpoint with zero GenAI calls."""
    ids = _seed_idor_fixtures(db_manager, storage_service, sample_png_bytes)
    genai_client = _wire_real_services(db_manager, storage_service, tmp_path, sample_png_bytes)

    monkeypatch.setattr(
        "app.auth.firebase_auth.get_raw_user",
        lambda _req: {
            "uid": "user_b",
            "email": "user_b@studio.com",
            "name": "User B",
            "is_anonymous": False,
        },
    )

    gen_a = ids["gen_a"]
    gen_b = ids["gen_b"]
    mb_a = ids["mb_a"]
    conv_a = ids["conv_a"]
    bg_a = ids["bg_a"]
    wd_a = ids["wd_a"]
    prop_a = ids["prop_a"]

    assert api_client.get(f"/api/generations/{gen_a}").status_code in (403, 404)
    assert api_client.get(f"/api/generations/{gen_a}/lineage").status_code in (403, 404)
    assert api_client.post(f"/api/generations/{gen_a}/restore").status_code in (403, 404)

    assert (
        api_client.post(
            "/api/moodboard/generate-baselines",
            json={"moodboard_id": mb_a, "master_prompt": "hijack"},
        ).status_code
        in (403, 404)
    )
    assert (
        api_client.post(
            "/api/generate/fine-tune",
            json={"parent_id": gen_a, "narrative": "hijack"},
        ).status_code
        in (403, 404)
    )

    assert (
        api_client.post(
            "/api/refine",
            json={"parent_id": gen_a, "prompt": "hijack"},
        ).status_code
        in (403, 404)
    )
    assert (
        api_client.post(
            "/api/refine",
            json={"parent_id": gen_b, "prompt": "hijack bg", "background_reference_id": bg_a},
        ).status_code
        in (403, 404)
    )
    assert (
        api_client.post(
            "/api/refine",
            json={"parent_id": gen_b, "prompt": "hijack conv", "conversation_id": conv_a},
        ).status_code
        in (403, 404)
    )
    assert api_client.get(f"/api/conversations/{conv_a}").status_code in (403, 404)
    assert api_client.delete(f"/api/backgrounds/{bg_a}").status_code in (403, 404)

    assert (
        api_client.post(
            "/api/inpaint",
            files={
                "image": ("src.png", sample_png_bytes, "image/png"),
                "mask": ("mask.png", sample_png_bytes, "image/png"),
            },
            data={"prompt": "edit region", "generation_id": gen_a},
        ).status_code
        in (403, 404)
    )

    assert api_client.get(f"/api/wardrobe/items/{wd_a}/image").status_code in (403, 404)
    assert api_client.get(f"/api/wardrobe/items/{wd_a}/upscaled-image").status_code in (403, 404)
    assert api_client.delete(f"/api/wardrobe/items/{wd_a}").status_code in (403, 404)
    assert api_client.post(f"/api/wardrobe/items/{wd_a}/upscale").status_code in (403, 404)
    assert api_client.post("/api/wardrobe/detect-regions", json={"generation_id": gen_a}).status_code in (403, 404)
    assert (
        api_client.post(
            "/api/wardrobe/compose",
            json={"parent_id": gen_a, "assignments": []},
        ).status_code
        in (403, 404)
    )
    assert (
        api_client.post(
            "/api/wardrobe/compose",
            json={
                "parent_id": gen_b,
                "assignments": [{"wardrobe_item_id": wd_a, "pin_number": 1}],
            },
        ).status_code
        in (403, 404)
    )

    assert api_client.get(f"/api/props/items/{prop_a}/image").status_code in (403, 404)
    assert api_client.get(f"/api/props/items/{prop_a}/upscaled-image").status_code in (403, 404)
    assert api_client.delete(f"/api/props/items/{prop_a}").status_code in (403, 404)
    assert api_client.post(f"/api/props/items/{prop_a}/upscale").status_code in (403, 404)
    assert (
        api_client.post(
            "/api/props/compose",
            json={"parent_id": gen_a, "assignments": []},
        ).status_code
        in (403, 404)
    )
    assert (
        api_client.post(
            "/api/props/compose",
            json={
                "parent_id": gen_b,
                "assignments": [{"prop_item_id": prop_a, "pin_number": 1}],
            },
        ).status_code
        in (403, 404)
    )

    assert api_client.post("/api/export/prepare", json={"generation_id": gen_a}).status_code == 403
    assert api_client.post("/api/export/bundle", json={"generation_id": gen_a}).status_code == 403

    assert genai_client.interactions.create.call_count == 0


def test_daily_spend_cap_blocks_all_paid_endpoints_with_429(
    api_client: TestClient,
    db_manager: FirestoreManager,
    storage_service: StorageService,
    tmp_path: Path,
    sample_png_bytes: bytes,
) -> None:
    """Enforce HTTP 429 on every paid AI endpoint once daily spend cap is reached."""
    genai_client = _wire_real_services(db_manager, storage_service, tmp_path, sample_png_bytes)

    db_manager.add_user_spend("local_dev_user", cost_usd=20.0, tokens=1000)

    paid_calls: Tuple[Tuple[str, Dict[str, object]], ...] = (
        ("/api/moodboard/analyze", {"files": [("files", ("mb.png", sample_png_bytes, "image/png"))]}),
        ("/api/moodboard/analyze-and-baselines", {"files": [("files", ("mb.png", sample_png_bytes, "image/png"))]}),
        ("/api/moodboard/generate-baselines", {"json": {"moodboard_id": "mb_1", "master_prompt": "test"}}),
        ("/api/moodboard/upload-direct-photo", {"files": {"file": ("photo.png", sample_png_bytes, "image/png")}}),
        ("/api/moodboard/resync-prompt", {"json": {"narrative": "test", "categories": {}}}),
        ("/api/moodboard/resync-levers", {"json": {"master_prompt": "test"}}),
        ("/api/moodboard/check-conflicts", {"json": {"master_prompt": "test"}}),
        ("/api/generate", {"json": {"aspect_ratio": "1:1"}}),
        ("/api/generate/fine-tune", {"json": {"narrative": "test"}}),
        ("/api/refine", {"json": {"parent_id": "g1", "prompt": "test"}}),
        (
            "/api/inpaint",
            {
                "files": {
                    "image": ("img.png", sample_png_bytes, "image/png"),
                    "mask": ("mask.png", sample_png_bytes, "image/png"),
                },
                "data": {"prompt": "edit"},
            },
        ),
        ("/api/wardrobe/upload", {"files": {"file": ("wardrobe.png", sample_png_bytes, "image/png")}}),
        ("/api/wardrobe/items/w1/upscale", {}),
        ("/api/wardrobe/detect-regions", {"json": {"generation_id": "g1"}}),
        ("/api/wardrobe/compose", {"json": {"parent_id": "g1", "assignments": []}}),
        ("/api/props/upload-sheet", {"files": {"file": ("props.png", sample_png_bytes, "image/png")}}),
        ("/api/props/upload-single", {"files": {"file": ("prop.png", sample_png_bytes, "image/png")}}),
        ("/api/props/items/p1/upscale", {}),
        ("/api/props/compose", {"json": {"parent_id": "g1", "assignments": []}}),
        ("/api/export/prepare", {"json": {"generation_id": "g1"}}),
    )

    for path, kwargs in paid_calls:
        res = api_client.post(path, **kwargs)
        assert res.status_code == 429, f"Expected 429 for {path}, got {res.status_code}: {res.text}"

    assert genai_client.interactions.create.call_count == 0
