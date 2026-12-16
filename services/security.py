"""Security, validation, password hashing, and RBAC helpers for Blissful Abodes."""

from datetime import date, datetime
from functools import wraps
import hmac
import re
import secrets
from flask import abort, flash, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_REGEX = re.compile(r"^\+?[0-9\s\-().]{7,20}$")
LOCAL_IMAGE_REGEX = re.compile(r"^[A-Za-z0-9_-]+\.(svg|png|jpg|jpeg|webp)$", re.IGNORECASE)


def generate_csrf_token() -> str:
    """Return or create a per-session cryptographically random CSRF token."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_token(submitted_token: str | None) -> bool:
    """Verify submitted CSRF token using constant-time comparison."""
    expected = session.get("_csrf_token")
    if not expected or not submitted_token:
        return False
    return hmac.compare_digest(str(expected), str(submitted_token))


def is_safe_image_url(value: str) -> bool:
    """Allow only safe local static image filenames or http(s) URLs."""
    val = (value or "").strip()
    if not val:
        return False
    if val.startswith("https://") or val.startswith("http://"):
        return True
    cleaned = val[7:] if val.startswith("images/") else val
    return bool(LOCAL_IMAGE_REGEX.match(cleaned))


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using PBKDF2-SHA256 via Werkzeug."""
    return generate_password_hash(plain_password, method="pbkdf2:sha256", salt_length=16)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verify a plaintext password against a stored password hash."""
    if not password_hash or not plain_password:
        return False
    return check_password_hash(password_hash, plain_password)


def is_valid_email(email: str) -> bool:
    """Validate email format."""
    return bool(email and len(email) <= 120 and EMAIL_REGEX.match(email.strip()))


def is_valid_phone(phone: str) -> bool:
    """Validate phone number format."""
    return bool(phone and PHONE_REGEX.match(phone.strip()))


def parse_iso_date(date_str: str) -> date | None:
    """Parse a YYYY-MM-DD string into a date object, or return None if invalid."""
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def get_current_user() -> dict | None:
    """Return the signed-in user dict from the Flask session, or None."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    return {
        "user_id": user_id,
        "full_name": session.get("full_name", "User"),
        "email": session.get("email", ""),
        "role": session.get("role", "guest"),
    }


def login_required(view_func):
    """Redirect unauthenticated visitors to the appropriate login portal."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please sign in to access this page.", "warning")
            if request.path.startswith("/admin"):
                return redirect(url_for("auth.admin_login", next=request.full_path))
            if request.path.startswith("/staff"):
                return redirect(url_for("auth.staff_login", next=request.full_path))
            return redirect(url_for("auth.login", next=request.full_path))
        return view_func(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str):
    """Restrict access to users whose session role matches allowed_roles."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            user_role = session.get("role")
            if user_role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
