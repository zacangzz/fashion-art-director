"""Authentication, whitelist management, and admin proxy API routes."""

import re
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from app.auth.firebase_auth import get_admin_user, get_current_user_profile
from app.dependencies import get_db_manager
from app.db.database import FirestoreManager
from app.utils.logger import get_logger

logger = get_logger("api_auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])


_EMAIL_REGEX = re.compile(r"^[^/\s@]+@[^/\s@]+\.[^/\s@]+$")


class InviteUserRequest(BaseModel):
    email: str = Field(..., description="Email address to invite / pre-authorize")
    role: str = Field("user", description="Role to assign: 'user' or 'admin'")

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _EMAIL_REGEX.match(clean):
            raise ValueError("A valid email address without '/' or whitespace is required.")
        return clean


class UpdateUserStatusRequest(BaseModel):
    status: Optional[str] = Field(None, description="'approved', 'pending_invite', 'disabled', or 'unauthorized'")
    role: Optional[str] = Field(None, description="'user' or 'admin'")


class UserProfileResponse(BaseModel):
    id: str
    uid: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    photo_url: Optional[str] = None
    role: str
    status: str
    is_approved: bool
    is_admin: bool
    total_spend_usd: float = 0.0
    total_spend_sgd: float = 0.0
    total_tokens: int = 0
    created_at: Optional[str] = None
    approved_at: Optional[str] = None
    last_login_at: Optional[str] = None
    is_proxy: bool = False
    proxied_by: Optional[Dict[str, Any]] = None
    real_user: Optional[Dict[str, Any]] = None


@router.get("/me", response_model=UserProfileResponse)
def get_my_profile(request: Request):
    """
    Returns the authenticated user's profile and approval status.
    Does not throw 403 if unapproved, so clients can display restriction details.
    """
    profile = get_current_user_profile(request)
    return UserProfileResponse(
        id=profile.get("id") or profile.get("uid") or "anonymous",
        uid=profile.get("uid") or profile.get("id") or "anonymous",
        email=profile.get("email"),
        display_name=profile.get("display_name"),
        photo_url=profile.get("photo_url"),
        role=profile.get("role", "user"),
        status=profile.get("status", "unauthorized"),
        is_approved=profile.get("is_approved", False),
        is_admin=profile.get("is_admin", False),
        total_spend_usd=profile.get("total_spend_usd", 0.0),
        total_spend_sgd=profile.get("total_spend_sgd", 0.0),
        total_tokens=profile.get("total_tokens", 0),
        created_at=profile.get("created_at"),
        approved_at=profile.get("approved_at"),
        last_login_at=profile.get("last_login_at"),
        is_proxy=profile.get("is_proxy", False),
        proxied_by=profile.get("proxied_by"),
        real_user=profile.get("real_user"),
    )


@router.get("/users")
def list_authorized_users(
    admin_user: dict = Depends(get_admin_user),
    db: FirestoreManager = Depends(get_db_manager),
):
    """
    (Admin only) Returns all registered users and pending invitations in the studio whitelist.
    """
    users = db.list_users(limit=200)
    
    # Calculate summary metrics
    total_users = len(users)
    approved_count = sum(1 for u in users if u.get("status") == "approved")
    pending_count = sum(1 for u in users if u.get("status") == "pending_invite")
    disabled_count = sum(1 for u in users if u.get("status") == "disabled")
    total_spend_usd = sum(u.get("total_spend_usd", 0.0) for u in users)
    total_spend_sgd = sum(u.get("total_spend_sgd", 0.0) for u in users)

    return {
        "users": users,
        "summary": {
            "total_users": total_users,
            "approved_count": approved_count,
            "pending_count": pending_count,
            "disabled_count": disabled_count,
            "total_spend_usd": round(total_spend_usd, 3),
            "total_spend_sgd": round(total_spend_sgd, 3),
        }
    }


@router.post("/invite")
def invite_user(
    body: InviteUserRequest,
    admin_user: dict = Depends(get_admin_user),
    db: FirestoreManager = Depends(get_db_manager),
):
    """
    (Admin only) Pre-authorizes an email address to join the Fashion Art Director Studio.
    """
    email = str(body.email).strip().lower()
    if "/" in email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid email address is required.",
        )

    if body.role not in ("user", "admin"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role must be either 'user' or 'admin'.",
        )

    invited_by = admin_user.get("uid") or admin_user.get("email") or "admin"
    record = db.create_user_invite(email=email, role=body.role, invited_by=invited_by)
    return {
        "status": "success",
        "message": f"Successfully pre-authorized {email} as {body.role}.",
        "user": record,
    }


@router.patch("/users/{user_id}/status")
def update_user_status_endpoint(
    user_id: str,
    body: UpdateUserStatusRequest,
    admin_user: dict = Depends(get_admin_user),
    db: FirestoreManager = Depends(get_db_manager),
):
    """
    (Admin only) Updates a user's approval status or role.
    """
    # Prevent admin from disabling, unapproving, or demoting themselves
    if user_id == admin_user.get("uid"):
        if body.status is not None and body.status != "approved":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot disable or unapprove your own administrator account.",
            )
        if body.role is not None and body.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot demote your own administrator role.",
            )

    updated = db.update_user_status(user_id=user_id, status=body.status, role=body.role)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID '{user_id}' not found.",
        )

    return {
        "status": "success",
        "message": f"User '{user_id}' updated successfully.",
        "user": updated,
    }


@router.delete("/users/{user_id}")
def delete_user_endpoint(
    user_id: str,
    admin_user: dict = Depends(get_admin_user),
    db: FirestoreManager = Depends(get_db_manager),
):
    """
    (Admin only) Removes a user or pending invite from the whitelist.
    """
    if user_id == admin_user.get("uid"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own administrator account.",
        )

    success = db.delete_user(user_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID '{user_id}' not found.",
        )

    return {
        "status": "success",
        "message": f"User '{user_id}' deleted successfully.",
    }
