"""Authentication and registration business logic for Blissful Abodes."""

from datetime import datetime, timezone
import uuid
from database import dynamodb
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

    existing = dynamodb.get_user_by_email(email)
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

    dynamodb.create_user(user_doc)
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

    user = dynamodb.get_user_by_email(email)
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
    user = dynamodb.get_user_by_id(user_id)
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

    updated = dynamodb.update_user_profile(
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
    user = dynamodb.get_user_by_id(user_id)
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

    dynamodb.update_user_profile(
        user_id,
        {
            "password_hash": hash_password(new_password),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return True, "Your password has been updated securely."
