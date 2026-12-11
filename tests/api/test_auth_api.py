"""Authentication, whitelist management, and admin user-proxy API tests.

Reading order:
1. Local-dev auth, invite, list, status update, and delete endpoints.
2. Admin `X-Proxy-User-Id` impersonation, privilege checks, and strict mirroring tests.
"""

from typing import Iterator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.db.database import FirestoreManager
from app.dependencies import get_db_manager
from app.main import app
from fakes import FakeFirestoreClient


@pytest.fixture
def seeded_auth_db() -> FirestoreManager:
    """Seed an isolated FirestoreManager with admin, approved, and pending-invite users."""
    manager = FirestoreManager(FakeFirestoreClient())
    manager.activate_user_on_login(
        uid="admin_uid",
        email="admin@studio.com",
        display_name="Admin Director",
        is_bootstrap_admin=True,
    )
    manager.activate_user_on_login(
        uid="target_user_1",
        email="designer@studio.com",
        display_name="Senior Designer",
        is_bootstrap_admin=False,
    )
    manager.update_user_status("target_user_1", status="approved", role="user")
    manager.create_user_invite(
        email="intern@studio.com",
        role="user",
        invited_by="admin@studio.com",
    )
    manager.activate_user_on_login(
        uid="regular_user_3",
        email="regular@studio.com",
        display_name="Regular User",
        is_bootstrap_admin=False,
    )
    manager.update_user_status("regular_user_3", status="approved", role="user")
    return manager


@pytest.fixture
def auth_client(seeded_auth_db: FirestoreManager) -> Iterator[TestClient]:
    """Provide a `TestClient` with both DI and `firebase_auth` bound to `seeded_auth_db`."""
    app.dependency_overrides[get_db_manager] = lambda: seeded_auth_db
    with patch("app.auth.firebase_auth.get_db_manager", return_value=seeded_auth_db):
        with TestClient(app) as test_client:
            yield test_client


def test_auth_me_local_dev(api_client: TestClient) -> None:
    """Test `/api/auth/me` returns local dev profile with admin status in local mode."""
    res = api_client.get("/api/auth/me", headers={"Authorization": "Bearer local_dev_token"})
    assert res.status_code == 200
    data = res.json()
    assert data["uid"] == "local_dev_user"
    assert data["role"] == "admin"
    assert data["is_approved"] is True
    assert data["is_admin"] is True


def test_auth_invite_and_list_users(api_client: TestClient) -> None:
    """Test admin can invite a user and list authorized users."""
    res = api_client.post(
        "/api/auth/invite",
        json={"email": "newdesigner@studio.com", "role": "user"},
        headers={"Authorization": "Bearer local_dev_token"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["user"]["email"] == "newdesigner@studio.com"
    assert data["user"]["status"] == "pending_invite"

    res = api_client.get(
        "/api/auth/users",
        headers={"Authorization": "Bearer local_dev_token"},
    )
    assert res.status_code == 200
    list_data = res.json()
    assert "users" in list_data
    assert "summary" in list_data
    assert list_data["summary"]["total_users"] >= 1
    assert any(u["email"] == "newdesigner@studio.com" for u in list_data["users"])


def test_auth_update_status_and_delete(
    api_client: TestClient,
    db_manager: FirestoreManager,
) -> None:
    """Test updating user status and deleting a user."""
    db_manager.create_user_invite("tobedeleted@studio.com", role="user")

    res = api_client.patch(
        "/api/auth/users/invite_tobedeleted@studio.com/status",
        json={"status": "disabled"},
        headers={"Authorization": "Bearer local_dev_token"},
    )
    assert res.status_code == 200
    assert res.json()["user"]["status"] == "disabled"

    del_res = api_client.delete(
        "/api/auth/users/invite_tobedeleted@studio.com",
        headers={"Authorization": "Bearer local_dev_token"},
    )
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "success"


def test_normal_admin_profile(auth_client: TestClient) -> None:
    """Admin calling `/api/auth/me` without proxy header gets own profile."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "admin_uid",
            "email": "admin@studio.com",
            "name": "Admin Director",
            "is_anonymous": False,
        }
        res = auth_client.get("/api/auth/me")
        assert res.status_code == 200
        data = res.json()
        assert data["email"] == "admin@studio.com"
        assert data["role"] == "admin"
        assert data["is_admin"] is True
        assert data["is_proxy"] is False
        assert data["proxied_by"] is None


def test_admin_can_proxy_existing_user(auth_client: TestClient) -> None:
    """Admin calling `/api/auth/me` with `X-Proxy-User-Id` gets proxied profile."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "admin_uid",
            "email": "admin@studio.com",
            "name": "Admin Director",
            "is_anonymous": False,
        }
        res = auth_client.get(
            "/api/auth/me",
            headers={"X-Proxy-User-Id": "target_user_1"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == "target_user_1"
        assert data["uid"] == "target_user_1"
        assert data["email"] == "designer@studio.com"
        assert data["display_name"] == "Senior Designer"
        assert data["role"] == "user"
        assert data["is_admin"] is False
        assert data["is_approved"] is True
        assert data["is_proxy"] is True
        assert data["proxied_by"]["email"] == "admin@studio.com"
        assert data["real_user"]["role"] == "admin"


def test_non_admin_cannot_proxy(auth_client: TestClient) -> None:
    """Non-admin user sending `X-Proxy-User-Id` receives 403 Forbidden."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "regular_user_3",
            "email": "regular@studio.com",
            "name": "Regular User",
            "is_anonymous": False,
        }
        res = auth_client.get(
            "/api/auth/me",
            headers={"X-Proxy-User-Id": "target_user_1"},
        )
        assert res.status_code == 403
        assert "Administrative privileges required" in res.json()["detail"]


def test_admin_proxy_nonexistent_user_returns_404(auth_client: TestClient) -> None:
    """Admin attempting to proxy a non-existent user receives 404 Not Found."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "admin_uid",
            "email": "admin@studio.com",
            "name": "Admin Director",
            "is_anonymous": False,
        }
        res = auth_client.get(
            "/api/auth/me",
            headers={"X-Proxy-User-Id": "nonexistent_ghost_id"},
        )
        assert res.status_code == 404
        assert "not found" in res.json()["detail"].lower()


def test_admin_routes_accessible_while_proxying(auth_client: TestClient) -> None:
    """Admin proxying as regular user can still access admin-only endpoints."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "admin_uid",
            "email": "admin@studio.com",
            "name": "Admin Director",
            "is_anonymous": False,
        }
        res = auth_client.get(
            "/api/auth/users",
            headers={"X-Proxy-User-Id": "target_user_1"},
        )
        assert res.status_code == 200
        data = res.json()
        assert "users" in data
        assert len(data["users"]) >= 3


def test_strict_mirroring_unapproved_target(auth_client: TestClient) -> None:
    """Admin proxying a pending-invite user receives 403 on protected generation endpoints."""
    with patch("app.auth.firebase_auth.get_raw_user") as mock_auth:
        mock_auth.return_value = {
            "uid": "admin_uid",
            "email": "admin@studio.com",
            "name": "Admin Director",
            "is_anonymous": False,
        }
        res = auth_client.get(
            "/api/history",
            headers={"X-Proxy-User-Id": "invite_intern@studio.com"},
        )
        assert res.status_code == 403
        assert "Access restricted" in res.json()["detail"]


def test_local_dev_user_can_proxy(auth_client: TestClient) -> None:
    """Local dev user with `Bearer local_dev_token` can proxy into another user."""
    res = auth_client.get(
        "/api/auth/me",
        headers={
            "Authorization": "Bearer local_dev_token",
            "X-Proxy-User-Id": "target_user_1",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["uid"] == "target_user_1"
    assert data["is_proxy"] is True
    assert data["proxied_by"]["uid"] == "local_dev_user"
