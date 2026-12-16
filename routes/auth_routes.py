"""Authentication routes for Guest, Staff, Admin portals and password resets."""

import logging
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from database import repository as db
from services import auth_service, email_service
from services.security import login_required

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__)


def _is_safe_redirect(target: str) -> bool:
    """Prevent open-redirect vulnerabilities on next= URLs."""
    return bool(target and target.startswith("/") and not target.startswith("//"))


def _render_login(
    portal: str,
    form_action_endpoint: str,
    next_url: str,
    db_connected: bool | None = None,
    db_status_message: str | None = None,
):
    """Render the login page with live active database connection status."""
    if db_connected is None or db_status_message is None:
        db_connected, db_status_message = db.verify_database_connection()
    return render_template(
        "auth/login.html",
        portal=portal,
        form_action=url_for(form_action_endpoint),
        next_url=next_url,
        db_connected=db_connected,
        db_status_message=db_status_message,
    )


def _handle_portal_login(portal: str, form_action_endpoint: str, default_redirect_endpoint: str):
    """Shared login handler enforcing portal role verification."""
    if session.get("user_id"):
        role = session.get("role")
        if role == "admin":
            return redirect(url_for("admin.dashboard"))
        if role == "staff":
            return redirect(url_for("staff.dashboard"))
        return redirect(url_for("guest.rooms"))

    next_url = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        try:
            ok, message, user = auth_service.authenticate_user(
                email=email, password=password, expected_role=portal
            )
        except Exception as exc:
            friendly = db.get_friendly_database_error(exc)
            logger.error("Database error during %s login: %s", portal, type(exc).__name__)
            flash(friendly, "warning")
            return _render_login(
                portal,
                form_action_endpoint,
                next_url,
                db_connected=False,
                db_status_message=friendly,
            )
        if not ok or not user:
            flash(message, "danger")
            db_ok, db_msg = db.verify_database_connection()
            return _render_login(
                portal,
                form_action_endpoint,
                next_url,
                db_connected=db_ok,
                db_status_message=db_msg,
            )

        session.clear()
        session.permanent = True
        session["user_id"] = user["user_id"]
        session["full_name"] = user["full_name"]
        session["email"] = user["email"]
        session["role"] = user["role"]

        flash(message, "success")
        if _is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(url_for(default_redirect_endpoint))

    return _render_login(portal, form_action_endpoint, next_url)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Guest login page."""
    return _handle_portal_login("guest", "auth.login", "guest.rooms")


@auth_bp.route("/staff/login", methods=["GET", "POST"])
def staff_login():
    """Staff portal login page."""
    return _handle_portal_login("staff", "auth.staff_login", "staff.dashboard")


@auth_bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    """Admin portal login page."""
    return _handle_portal_login("admin", "auth.admin_login", "admin.dashboard")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Guest account registration page."""
    if session.get("user_id"):
        return redirect(url_for("main.index"))

    if request.method == "POST":
        try:
            ok, message, _ = auth_service.register_guest(
                full_name=request.form.get("full_name", ""),
                email=request.form.get("email", ""),
                phone=request.form.get("phone", ""),
                password=request.form.get("password", ""),
                confirm_password=request.form.get("confirm_password", ""),
            )
        except Exception as exc:
            logger.error("Database error during registration: %s", type(exc).__name__)
            flash(db.get_friendly_database_error(exc), "warning")
            return render_template("auth/register.html")
        if not ok:
            flash(message, "danger")
            return render_template("auth/register.html")

        flash(message, "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Request a password reset link when SMTP email is configured."""
    if session.get("user_id"):
        return redirect(url_for("auth.profile"))

    smtp_ready = email_service.is_smtp_configured()
    if request.method == "POST":
        email = request.form.get("email", "")
        try:
            ok, message = auth_service.request_password_reset(
                email=email,
                build_reset_url=lambda tok: url_for("auth.reset_password", token=tok, _external=True),
            )
            flash(message, "success" if ok else "warning")
        except Exception as exc:
            logger.error("Database error during forgot_password: %s", type(exc).__name__)
            flash(db.get_friendly_database_error(exc), "warning")
        return redirect(url_for("auth.forgot_password"))

    return render_template("auth/forgot_password.html", smtp_configured=smtp_ready)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    """Reset password using a valid single-use email token."""
    try:
        valid, msg, _ = auth_service.validate_password_reset_token(token)
    except Exception as exc:
        logger.error("Database error validating reset token: %s", type(exc).__name__)
        flash(db.get_friendly_database_error(exc), "warning")
        return redirect(url_for("auth.forgot_password"))
    if not valid:
        flash(msg, "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        try:
            ok, reset_msg = auth_service.reset_password_with_token(
                raw_token=token,
                new_password=request.form.get("new_password", ""),
                confirm_password=request.form.get("confirm_password", ""),
            )
        except Exception as exc:
            logger.error("Database error resetting password: %s", type(exc).__name__)
            flash(db.get_friendly_database_error(exc), "warning")
            return render_template("auth/reset_password.html", token=token)
        if not ok:
            flash(reset_msg, "danger")
            return render_template("auth/reset_password.html", token=token)
        flash(reset_msg, "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", token=token)


@auth_bp.route("/logout")
def logout():
    """Clear user session and redirect to homepage."""
    session.clear()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("main.index"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """View and update the signed-in user's profile information."""
    user_id = session["user_id"]
    if request.method == "POST":
        ok, message, updated = auth_service.update_profile(
            user_id=user_id,
            full_name=request.form.get("full_name", ""),
            phone=request.form.get("phone", ""),
        )
        if ok and updated:
            session["full_name"] = updated["full_name"]
            flash(message, "success")
        else:
            flash(message, "danger")
        return redirect(url_for("auth.profile"))

    user_profile = auth_service.get_user_profile(user_id)
    if not user_profile:
        session.clear()
        flash("Account not found. Please sign in again.", "warning")
        return redirect(url_for("auth.login"))
    return render_template("auth/profile.html", profile=user_profile)


@auth_bp.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    """Change the signed-in user's password."""
    ok, message = auth_service.change_password(
        user_id=session["user_id"],
        current_password=request.form.get("current_password", ""),
        new_password=request.form.get("new_password", ""),
        confirm_password=request.form.get("confirm_password", ""),
    )
    flash(message, "success" if ok else "danger")
    return redirect(url_for("auth.profile"))
