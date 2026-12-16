"""Staff operations routes for check-in, check-out, and room status updates."""

import logging
from flask import Blueprint, flash, redirect, render_template, request, url_for
from database import repository as db
from services import booking_service, room_service
from services.security import role_required

logger = logging.getLogger(__name__)
staff_bp = Blueprint("staff", __name__, url_prefix="/staff")


@staff_bp.route("/dashboard")
@role_required("staff", "admin")
def dashboard():
    """Render the Staff Operations Dashboard."""
    status_filter = request.args.get("status", "").strip()
    all_rooms = []
    all_bookings = []
    summary = {
        "arrivals_count": 0,
        "active_stays": 0,
        "cleaning_count": 0,
        "available_count": 0,
    }

    try:
        all_rooms = room_service.get_all_rooms()
        all_bookings = booking_service.get_all_bookings(status_filter=status_filter)
        unfiltered_bookings = booking_service.get_all_bookings()
        summary = {
            "arrivals_count": sum(1 for b in unfiltered_bookings if b.get("status") == "Confirmed"),
            "active_stays": sum(1 for b in unfiltered_bookings if b.get("status") == "Checked-In"),
            "cleaning_count": sum(1 for r in all_rooms if r.get("status") == "Cleaning"),
            "available_count": sum(1 for r in all_rooms if r.get("status") == "Available"),
        }
    except Exception as exc:
        logger.warning("Staff dashboard database error: %s", exc)
        flash(db.get_friendly_database_error(exc), "warning")

    return render_template(
        "staff/dashboard.html",
        rooms=all_rooms,
        bookings=all_bookings,
        summary=summary,
        status_filter=status_filter,
    )


@staff_bp.route("/rooms/<room_id>/status", methods=["POST"])
@role_required("staff", "admin")
def update_room_status(room_id: str):
    """Update a room's housekeeping or availability status."""
    new_status = request.form.get("status", "").strip()
    ok, message = room_service.change_room_status(room_id, new_status)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("staff.dashboard"))


@staff_bp.route("/bookings/<booking_id>/checkin", methods=["POST"])
@role_required("staff", "admin")
def checkin_booking(booking_id: str):
    """Check in a confirmed guest reservation."""
    ok, message = booking_service.check_in_booking(booking_id)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("staff.dashboard"))


@staff_bp.route("/bookings/<booking_id>/checkout", methods=["POST"])
@role_required("staff", "admin")
def checkout_booking(booking_id: str):
    """Check out an active guest stay."""
    ok, message = booking_service.check_out_booking(booking_id)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("staff.dashboard"))
