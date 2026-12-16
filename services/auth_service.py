"""Authentication, registration, profile, and password reset business logic for Blissful Abodes."""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import uuid
from config import reload_runtime_settings
from database import repository as db
from services import email_service
from services.security import (
    hash_password,
    is_valid_email,
    is_valid_phone,
    verify_password,
)


def register_guest(
    full_name: str,
    email: str,
    phone: str,
    password: str,
    confirm_password: str,
) -> tuple[bool, str, dict | None]:
    """Validate and create a new guest user account."""
    full_name = (full_name or "").strip()
    email = (email or "").strip().lower()
    phone = (phone or "").strip()

    if len(full_name) < 2 or len(full_name) > 80:
        return False, "Full name must be between 2 and 80 characters.", None

    if not is_valid_email(email):
        return False, "Please enter a valid email address.", None

    if not is_valid_phone(phone):
        return False, "Please enter a valid phone number.", None

    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long.", None

    if password != confirm_password:
        return False, "Passwords do not match.", None

    existing = db.get_user_by_email(email)
    if existing:
        return False, "An account with that email already exists.", None

    user_doc = {
        "user_id": f"USR-{uuid.uuid4().hex[:10].upper()}",
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "password_hash": hash_password(password),
        "role": "guest",
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    db.create_user(user_doc)
    return True, "Account created successfully! Please sign in.", user_doc


def authenticate_user(
    email: str,
    password: str,
    expected_role: str | None = None,
) -> tuple[bool, str, dict | None]:
    """Authenticate a user by email, password, active flag, and portal role."""
    email = (email or "").strip().lower()
    if not email or not password:
        return False, "Email and password are required.", None

    user = db.get_user_by_email(email)
    if not user or not verify_password(user.get("password_hash", ""), password):
        return False, "Invalid email or password.", None

    if not user.get("is_active", True):
        return False, "This account has been deactivated. Contact an administrator.", None

    if expected_role and user.get("role") != expected_role:
        return (
            False,
            f"Access denied. Please use the {user.get('role', 'guest').title()} login portal.",
            None,
        )

    return True, f"Welcome back, {user.get('full_name')}!", user


def get_user_profile(user_id: str) -> dict | None:
    """Fetch full user profile excluding password_hash."""
    user = db.get_user_by_id(user_id)
    if not user:
        return None
    safe_user = dict(user)
    safe_user.pop("password_hash", None)
    return safe_user


def update_profile(user_id: str, full_name: str, phone: str) -> tuple[bool, str, dict | None]:
    """Validate and update a signed-in user's name and phone number."""
    full_name = (full_name or "").strip()
    phone = (phone or "").strip()

    if len(full_name) < 2 or len(full_name) > 80:
        return False, "Full name must be between 2 and 80 characters.", None

    if not is_valid_phone(phone):
        return False, "Please enter a valid phone number.", None

    updated = db.update_user_profile(
        user_id,
        {
            "full_name": full_name,
            "phone": phone,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    if not updated:
        return False, "Account could not be found.", None

    return True, "Profile updated successfully.", updated


def change_password(
    user_id: str,
    current_password: str,
    new_password: str,
    confirm_password: str,
) -> tuple[bool, str]:
    """Verify current password and securely store a new hashed password."""
    user = db.get_user_by_id(user_id)
    if not user:
        return False, "Account could not be found."

    if not verify_password(user.get("password_hash", ""), current_password):
        return False, "Current password is incorrect."

    if not new_password or len(new_password) < 8:
        return False, "New password must be at least 8 characters long."

    if new_password != confirm_password:
        return False, "New passwords do not match."

    if current_password == new_password:
        return False, "New password must be different from your current password."

    db.update_user_profile(
        user_id,
        {
            "password_hash": hash_password(new_password),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return True, "Your password has been updated securely."


def _hash_reset_token(raw_token: str) -> str:
    """Hash a raw reset token with SHA-256 before persistence."""
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def request_password_reset(email: str, build_reset_url) -> tuple[bool, str]:
    """Create a time-limited single-use reset link and send it via SMTP when configured."""
    normalized_email = (email or "").strip().lower()
    if not is_valid_email(normalized_email):
        return False, "Please enter a valid email address."

    if not email_service.is_smtp_configured():
        return (
            False,
            "Password reset emails cannot be sent yet because SMTP email is not configured. "
            "Configure SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, and SMTP_FROM_EMAIL.",
        )

    user = db.get_user_by_email(normalized_email)
    if not user or not user.get("is_active", True):
        # Privacy-safe response when SMTP is enabled
        return (
            True,
            "If an active account with that email exists, a password reset link has been sent.",
        )

    cfg = reload_runtime_settings()
    expiry_minutes = cfg["password_reset_expiry_minutes"]
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(minutes=expiry_minutes)).isoformat()

    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_reset_token(raw_token)
    db.create_password_reset_token(
        token_hash=token_hash,
        user_id=user["user_id"],
        expires_at=expires_at,
        created_at=now.isoformat(),
    )

    reset_url = build_reset_url(raw_token)
    sent, err_msg = email_service.send_password_reset_email(
        to_email=user["email"],
        full_name=user.get("full_name", "Guest"),
        reset_url=reset_url,
        expiry_minutes=expiry_minutes,
    )
    if not sent:
        db.mark_password_reset_used(token_hash, now.isoformat(), user_id=user["user_id"])
        return False, err_msg

    return (
        True,
        "If an active account with that email exists, a password reset link has been sent.",
    )


def validate_password_reset_token(raw_token: str) -> tuple[bool, str, dict | None]:
    """Validate that a password reset token exists, is unused, and has not expired."""
    token = (raw_token or "").strip()
    if len(token) < 16:
        return False, "Invalid password reset link.", None

    token_hash = _hash_reset_token(token)
    record = db.get_password_reset_token(token_hash)
    if not record or record.get("used_at"):
        return False, "This password reset link is invalid or has already been used.", None

    try:
        expires_dt = datetime.fromisoformat(record["expires_at"])
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=timezone.utc)
    except (ValueError, KeyError):
        return False, "This password reset link is invalid.", None

    if datetime.now(timezone.utc) > expires_dt:
        return False, "This password reset link has expired. Please request a new one.", None

    return True, "Valid token.", record


def reset_password_with_token(
    raw_token: str,
    new_password: str,
    confirm_password: str,
) -> tuple[bool, str]:
    """Reset a user's password after verifying the single-use reset token."""
    ok, msg, record = validate_password_reset_token(raw_token)
    if not ok or not record:
        return False, msg

    if not new_password or len(new_password) < 8:
        return False, "New password must be at least 8 characters long."
    if new_password != confirm_password:
        return False, "Passwords do not match."

    now_iso = datetime.now(timezone.utc).isoformat()
    updated = db.update_user_profile(
        record["user_id"],
        {
            "password_hash": hash_password(new_password),
            "updated_at": now_iso,
        },
    )
    if not updated:
        return False, "Associated account could not be found."

    db.mark_password_reset_used(
        record["token_hash"],
        now_iso,
        user_id=record["user_id"],
    )
    return True, "Your password has been reset successfully. You can now sign in."
