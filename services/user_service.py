"""User & staff account administration services for Blissful Abodes."""

from datetime import datetime, timezone
import uuid
from database import dynamodb
from services.security import hash_password, is_valid_email, is_valid_phone


def get_users_grouped() -> tuple[list[dict], list[dict]]:
    """Return (guests, staff_and_admins) lists sorted by creation date."""
    users = dynamodb.list_users()
    users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
    guests = [u for u in users if u.get("role") == "guest"]
    staff_members = [u for u in users if u.get("role") in ("staff", "admin")]
    return guests, staff_members


def create_staff_or_admin(
    full_name: str,
    email: str,
    phone: str,
    role: str,
    password: str,
) -> tuple[bool, str]:
    """Create a staff or admin account from the Admin panel."""
    full_name = (full_name or "").strip()
    email = (email or "").strip().lower()
    phone = (phone or "").strip()
    role = (role or "").strip().lower()

    if len(full_name) < 2 or len(full_name) > 80:
        return False, "Full name must be between 2 and 80 characters."
    if not is_valid_email(email):
        return False, "Please provide a valid email address."
    if not is_valid_phone(phone):
        return False, "Please provide a valid phone number."
    if role not in ("staff", "admin"):
        return False, "Role must be either staff or admin."
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."

    if dynamodb.get_user_by_email(email):
        return False, "An account with that email already exists."

    user_doc = {
        "user_id": f"USR-{uuid.uuid4().hex[:10].upper()}",
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "password_hash": hash_password(password),
        "role": role,
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    dynamodb.create_user(user_doc)
    return True, f"{role.title()} account created for {email}."


def toggle_user_active(user_id: str, acting_admin_id: str) -> tuple[bool, str]:
    """Enable or disable a user account."""
    if user_id == acting_admin_id:
        return False, "You cannot disable your own active admin session."

    user = dynamodb.get_user_by_id(user_id)
    if not user:
        return False, "User account not found."

    new_state = not bool(user.get("is_active", True))
    dynamodb.update_user_status(user_id, new_state)
    state_label = "activated" if new_state else "disabled"
    return True, f"Account {user['email']} has been {state_label}."


def delete_user_account(user_id: str, acting_admin_id: str) -> tuple[bool, str]:
    """Permanently remove a user account."""
    if user_id == acting_admin_id:
        return False, "You cannot delete your own active admin account."

    user = dynamodb.get_user_by_id(user_id)
    if not user:
        return False, "User account not found."

    dynamodb.delete_user_by_id(user_id)
    return True, f"Account {user['email']} deleted."
