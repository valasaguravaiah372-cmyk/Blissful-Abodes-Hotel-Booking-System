"""Admin executive routes for analytics, room CRUD, user management, and bookings."""

import logging
from flask import Blueprint, flash, redirect, render_template, request, url_for
from database import dynamodb
from services import analytics_service, booking_service, room_service, user_service
from services.security import get_current_user, role_required

logger = logging.getLogger(__name__)
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    """Render Admin dashboard with revenue analytics and occupancy metrics."""
    analytics = {
        "total_revenue": 0.0,
        "total_bookings": 0,
        "confirmed_bookings": 0,
        "checked_in_bookings": 0,
        "cancelled_bookings": 0,
        "total_rooms": 0,
        "available_rooms": 0,
        "occupancy_rate": 0.0,
        "total_guests": 0,
        "total_staff": 0,
        "revenue_by_category": [],
        "recent_bookings": [],
    }
    try:
        analytics = analytics_service.get_admin_analytics()
    except Exception as exc:
        logger.warning("Admin dashboard DynamoDB error: %s", exc)
        flash(dynamodb.get_friendly_dynamodb_error(exc), "warning")
    return render_template("admin/dashboard.html", analytics=analytics)


@admin_bp.route("/rooms")
@role_required("admin")
def rooms():
    """Manage all hotel rooms and suites."""
    all_rooms = []
    try:
        all_rooms = room_service.get_all_rooms()
    except Exception as exc:
        logger.warning("Admin rooms DynamoDB error: %s", exc)
        flash(dynamodb.get_friendly_dynamodb_error(exc), "warning")
    return render_template("admin/rooms.html", rooms=all_rooms)


@admin_bp.route("/rooms/add", methods=["POST"])
@role_required("admin")
def add_room():
    """Add a new room to inventory."""
    ok, message = room_service.add_room(request.form)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.rooms"))


@admin_bp.route("/rooms/<room_id>/update", methods=["POST"])
@role_required("admin")
def update_room(room_id: str):
    """Update an existing room's details."""
    ok, message = room_service.edit_room(room_id, request.form)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.rooms"))


@admin_bp.route("/rooms/<room_id>/delete", methods=["POST"])
@role_required("admin")
def delete_room(room_id: str):
    """Delete a room from inventory."""
    ok, message = room_service.remove_room(room_id)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.rooms"))


@admin_bp.route("/users")
@role_required("admin")
def users():
    """View and manage guest and staff/admin accounts."""
    guests, staff_members = [], []
    try:
        guests, staff_members = user_service.get_users_grouped()
    except Exception as exc:
        logger.warning("Admin users DynamoDB error: %s", exc)
        flash(dynamodb.get_friendly_dynamodb_error(exc), "warning")
    return render_template(
        "admin/users.html", guests=guests, staff_members=staff_members
    )


@admin_bp.route("/users/add-staff", methods=["POST"])
@role_required("admin")
def add_staff():
    """Create a new staff or admin user account."""
    ok, message = user_service.create_staff_or_admin(
        full_name=request.form.get("full_name", ""),
        email=request.form.get("email", ""),
        phone=request.form.get("phone", ""),
        role=request.form.get("role", "staff"),
        password=request.form.get("password", ""),
    )
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user_status(user_id: str):
    """Activate or deactivate a guest or staff account."""
    admin_user = get_current_user()
    ok, message = user_service.toggle_user_active(user_id, admin_user["user_id"])
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id: str):
    """Delete a guest or staff account."""
    admin_user = get_current_user()
    ok, message = user_service.delete_user_account(user_id, admin_user["user_id"])
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.users"))


@admin_bp.route("/bookings")
@role_required("admin")
def bookings():
    """View and manage all reservations."""
    status_filter = request.args.get("status", "").strip()
    all_bookings = []
    try:
        all_bookings = booking_service.get_all_bookings(status_filter=status_filter)
    except Exception as exc:
        logger.warning("Admin bookings DynamoDB error: %s", exc)
        flash(dynamodb.get_friendly_dynamodb_error(exc), "warning")
    return render_template(
        "admin/bookings.html", bookings=all_bookings, status_filter=status_filter
    )


@admin_bp.route("/bookings/<booking_id>/status", methods=["POST"])
@role_required("admin")
def update_booking_status(booking_id: str):
    """Update any booking's status."""
    new_status = request.form.get("status", "").strip()
    ok, message = booking_service.admin_set_booking_status(booking_id, new_status)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.bookings"))
