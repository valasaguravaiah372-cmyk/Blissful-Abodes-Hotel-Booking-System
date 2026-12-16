"""Guest routes for browsing rooms, booking stays, and managing reservations."""

import logging
from flask import Blueprint, flash, redirect, render_template, request, url_for
from database import repository as db
from services import booking_service, email_service, room_service
from services.security import get_current_user, role_required

logger = logging.getLogger(__name__)
guest_bp = Blueprint("guest", __name__)


@guest_bp.route("/rooms")
def rooms():
    """Browse, search, and filter available hotel rooms."""
    filters = {
        "check_in": request.args.get("check_in", "").strip(),
        "check_out": request.args.get("check_out", "").strip(),
        "category": request.args.get("category", "").strip(),
        "guests": request.args.get("guests", "").strip(),
        "max_price": request.args.get("max_price", "").strip(),
        "search": request.args.get("search", "").strip(),
    }

    matching_rooms = []
    try:
        matching_rooms, warning = room_service.search_rooms(**filters)
        if warning:
            flash(warning, "warning")
    except Exception as exc:
        logger.warning("Unable to query rooms: %s", exc)
        flash(db.get_friendly_database_error(exc), "warning")

    return render_template("guest/rooms.html", rooms=matching_rooms, filters=filters)


@guest_bp.route("/rooms/<room_id>")
def room_detail(room_id: str):
    """Display full details and booking calculator for a single room."""
    try:
        room = room_service.get_room(room_id)
    except Exception as exc:
        logger.error("Unable to load room %s: %s", room_id, type(exc).__name__)
        flash(db.get_friendly_database_error(exc), "warning")
        return redirect(url_for("guest.rooms"))
    if not room:
        flash("Requested room was not found.", "danger")
        return redirect(url_for("guest.rooms"))

    check_in = request.args.get("check_in", "").strip()
    check_out = request.args.get("check_out", "").strip()
    guests = request.args.get("guests", "2").strip()

    is_available = True
    availability_message = ""
    if check_in and check_out:
        try:
            is_available, availability_message = booking_service.is_room_available_for_dates(
                room_id, check_in, check_out
            )
        except Exception as exc:
            logger.error("Unable to check availability for room %s: %s", room_id, type(exc).__name__)
            flash(db.get_friendly_database_error(exc), "warning")

    return render_template(
        "guest/room_detail.html",
        room=room,
        check_in=check_in,
        check_out=check_out,
        guests=guests,
        is_available=is_available,
        availability_message=availability_message,
    )


@guest_bp.route("/rooms/<room_id>/book", methods=["POST"])
@role_required("guest")
def book_room(room_id: str):
    """Submit a new guest room reservation."""
    user = get_current_user()
    check_in = request.form.get("check_in", "").strip()
    check_out = request.form.get("check_out", "").strip()
    guests_count = request.form.get("guests_count", "1").strip()
    special_requests = request.form.get("special_requests", "").strip()

    try:
        ok, message, booking = booking_service.create_reservation(
            user=user,
            room_id=room_id,
            check_in_str=check_in,
            check_out_str=check_out,
            guests_count_raw=guests_count,
            special_requests=special_requests,
        )
    except Exception as exc:
        logger.error("Database error while creating reservation for room %s: %s", room_id, type(exc).__name__)
        flash(db.get_friendly_database_error(exc), "warning")
        return redirect(url_for("guest.room_detail", room_id=room_id))
    if not ok or not booking:
        flash(message, "danger")
        return redirect(
            url_for(
                "guest.room_detail",
                room_id=room_id,
                check_in=check_in,
                check_out=check_out,
                guests=guests_count,
            )
        )

    flash(message, "success")
    if not email_service.is_smtp_configured():
        flash(
            "Booking saved! Confirmation emails are inactive because SMTP is not configured (set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM_EMAIL).",
            "info",
        )
    return redirect(url_for("guest.booking_confirmation", booking_id=booking["booking_id"]))


@guest_bp.route("/bookings/<booking_id>/confirmation")
@role_required("guest")
def booking_confirmation(booking_id: str):
    """Display printable booking confirmation receipt for a guest."""
    user = get_current_user()
    booking = booking_service.get_booking_for_guest(booking_id, user["user_id"])
    if not booking:
        flash("Reservation confirmation not found.", "danger")
        return redirect(url_for("guest.bookings"))
    return render_template("guest/booking_confirmation.html", booking=booking)


@guest_bp.route("/my-bookings")
@role_required("guest")
def bookings():
    """Display the signed-in guest's booking history."""
    user = get_current_user()
    guest_bookings = []
    try:
        guest_bookings = booking_service.get_guest_bookings(user["user_id"])
    except Exception as exc:
        logger.error("Database error loading guest bookings: %s", type(exc).__name__)
        flash(db.get_friendly_database_error(exc), "warning")
    return render_template("guest/bookings.html", bookings=guest_bookings)


@guest_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
@role_required("guest")
def cancel_booking(booking_id: str):
    """Cancel a confirmed guest reservation."""
    user = get_current_user()
    ok, message = booking_service.cancel_guest_booking(booking_id, user["user_id"])
    flash(message, "success" if ok else "danger")
    return redirect(url_for("guest.bookings"))
