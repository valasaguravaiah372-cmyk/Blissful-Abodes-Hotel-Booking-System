"""Reservation, overlap-prevention, check-in/out, and notification orchestration."""

from datetime import date, datetime, timezone
import logging
import threading
import uuid
from config import Config, reload_runtime_settings
from database import repository as db
from services import email_service
from services.security import parse_iso_date

logger = logging.getLogger(__name__)
_booking_lock = threading.Lock()
ACTIVE_RESERVATION_STATUSES = {"Confirmed", "Checked-In"}


def _send_booking_notification(event_type: str, booking: dict) -> None:
    """Dispatch SMTP booking emails (primary) and optional AWS SNS alerts safely."""
    try:
        email_service.send_booking_emails(event_type, booking)
    except Exception as exc:
        logger.warning("SMTP email dispatch failed (booking preserved): %s", exc)

    cfg = reload_runtime_settings()
    if not cfg["sns_enabled"]:
        return

    try:
        from services import sns_service

        sns_service.publish_booking_event(event_type, booking)
        if event_type == "BOOKING_CONFIRMED":
            sns_service.publish_admin_alert(
                f"New Booking {booking.get('booking_id')}",
                (
                    f"Guest: {booking.get('guest_name')} ({booking.get('guest_email')})\n"
                    f"Suite: {booking.get('room_name')} (#{booking.get('room_number')})\n"
                    f"Dates: {booking.get('check_in')} to {booking.get('check_out')}\n"
                    f"Total: {Config.CURRENCY_SYMBOL}{float(booking.get('total_price', 0)):.2f}"
                ),
                dedup_id=booking.get("booking_id"),
            )
            guest_user = db.get_user_by_id(booking.get("user_id", ""))
            if guest_user and guest_user.get("phone"):
                sms_text = (
                    f"Blissful Abodes: Booking {booking.get('booking_id')} confirmed for "
                    f"{booking.get('room_name')} ({booking.get('check_in')} to {booking.get('check_out')}). "
                    f"Total: {Config.CURRENCY_SYMBOL}{float(booking.get('total_price', 0)):.2f}"
                )
                sns_service.send_sms_notification(guest_user["phone"], sms_text)
    except ImportError:
        logger.info("SNS service not initialized; skipping optional SNS for %s.", booking.get("booking_id"))
    except Exception as exc:
        logger.warning("Optional SNS notification failed (booking preserved): %s", exc)


def is_room_available_for_dates(
    room_id: str,
    check_in_str: str,
    check_out_str: str,
) -> tuple[bool, str]:
    """Check if a room has zero overlapping active reservations for [check_in, check_out)."""
    req_start = parse_iso_date(check_in_str)
    req_end = parse_iso_date(check_out_str)

    if not req_start or not req_end:
        return False, "Check-in and check-out dates must use YYYY-MM-DD format."
    if req_start < date.today():
        return False, "Check-in date cannot be in the past."
    if req_end <= req_start:
        return False, "Check-out date must be at least 1 day after check-in."
    if (req_end - req_start).days > 60:
        return False, "Single reservations cannot exceed 60 nights."

    room = db.get_room_by_id(room_id)
    if not room:
        return False, "Selected room does not exist."
    if room.get("status") == "Maintenance":
        return False, "This room is currently under maintenance."

    existing_bookings = db.list_bookings_by_room(room_id)
    for b in existing_bookings:
        if b.get("status") not in ACTIVE_RESERVATION_STATUSES:
            continue
        existing_start = parse_iso_date(b.get("check_in", ""))
        existing_end = parse_iso_date(b.get("check_out", ""))
        if not existing_start or not existing_end:
            continue

        # Half-open interval overlap check: [req_start, req_end) vs [existing_start, existing_end)
        if req_start < existing_end and req_end > existing_start:
            return (
                False,
                f"Room is already reserved from {existing_start.isoformat()} to {existing_end.isoformat()}. Please choose different dates.",
            )

    return True, "Room is available for your selected dates."


def create_reservation(
    user: dict,
    room_id: str,
    check_in_str: str,
    check_out_str: str,
    guests_count_raw: str,
    special_requests: str = "",
) -> tuple[bool, str, dict | None]:
    """Validate and atomically create a non-overlapping room booking."""
    try:
        guests_count = int(guests_count_raw)
    except (TypeError, ValueError):
        return False, "Please select a valid number of guests.", None

    room = db.get_room_by_id(room_id)
    if not room:
        return False, "Room not found.", None

    if guests_count < 1 or guests_count > int(room.get("capacity", 1)):
        return (
            False,
            f"Guest count must be between 1 and {room.get('capacity')} for this suite.",
            None,
        )

    special_requests = (special_requests or "").strip()[:300]

    with _booking_lock:
        # Explicit duplicate submission guard for the same guest, suite, and exact dates
        existing_guest_bookings = db.list_bookings_by_user(user["user_id"])
        for existing in existing_guest_bookings:
            if (
                existing.get("status") in ACTIVE_RESERVATION_STATUSES
                and existing.get("room_id") == room_id
                and existing.get("check_in") == check_in_str
                and existing.get("check_out") == check_out_str
            ):
                return (
                    False,
                    f"Duplicate reservation blocked: you already hold active booking {existing['booking_id']} for these dates.",
                    None,
                )

        available, message = is_room_available_for_dates(room_id, check_in_str, check_out_str)
        if not available:
            return False, message, None

        start_date = parse_iso_date(check_in_str)
        end_date = parse_iso_date(check_out_str)
        nights = (end_date - start_date).days

        nightly_rate = float(room["price_per_night"])
        subtotal = round(nights * nightly_rate, 2)
        tax_amount = round(subtotal * Config.TAX_RATE, 2)
        total_price = round(subtotal + tax_amount, 2)

        booking_doc = {
            "booking_id": f"BK-{uuid.uuid4().hex[:8].upper()}",
            "user_id": user["user_id"],
            "guest_name": user["full_name"],
            "guest_email": user["email"],
            "room_id": room["room_id"],
            "room_number": room["room_number"],
            "room_name": room["name"],
            "room_category": room["category"],
            "check_in": start_date.isoformat(),
            "check_out": end_date.isoformat(),
            "nights": nights,
            "guests_count": guests_count,
            "nightly_rate": nightly_rate,
            "subtotal": subtotal,
            "tax_amount": tax_amount,
            "total_price": total_price,
            "special_requests": special_requests,
            "status": "Confirmed",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        db.create_booking(booking_doc)

    _send_booking_notification("BOOKING_CONFIRMED", booking_doc)
    return (
        True,
        f"Reservation {booking_doc['booking_id']} confirmed! Total: {Config.CURRENCY_SYMBOL}{total_price:.2f}.",
        booking_doc,
    )


def get_guest_bookings(user_id: str) -> list[dict]:
    """Return a guest's bookings sorted newest-first."""
    bookings = db.list_bookings_by_user(user_id)
    bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
    return bookings


def get_booking_for_guest(booking_id: str, user_id: str) -> dict | None:
    """Return a single booking only if it belongs to the specified guest."""
    booking = db.get_booking_by_id(booking_id)
    if not booking or booking.get("user_id") != user_id:
        return None
    return booking


def get_all_bookings(status_filter: str = "") -> list[dict]:
    """Return all hotel bookings, optionally filtered by status."""
    bookings = db.list_bookings()
    if status_filter:
        bookings = [b for b in bookings if b.get("status") == status_filter]
    bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
    return bookings


def cancel_guest_booking(booking_id: str, user_id: str) -> tuple[bool, str]:
    """Allow a guest to cancel their own Confirmed reservation."""
    booking = db.get_booking_by_id(booking_id)
    if not booking or booking.get("user_id") != user_id:
        return False, "Reservation not found."

    if booking.get("status") != "Confirmed":
        return False, f"Cannot cancel a reservation with status '{booking.get('status')}'."

    db.update_booking_status(booking_id, "Cancelled")
    booking["status"] = "Cancelled"
    _send_booking_notification("BOOKING_CANCELLED", booking)
    return True, f"Reservation {booking_id} has been cancelled."


def check_in_booking(booking_id: str) -> tuple[bool, str]:
    """Mark a Confirmed booking as Checked-In and set room status to Occupied."""
    booking = db.get_booking_by_id(booking_id)
    if not booking:
        return False, "Reservation not found."
    if booking.get("status") != "Confirmed":
        return False, "Only Confirmed reservations can be checked in."

    db.update_booking_status(booking_id, "Checked-In")
    db.update_room(booking["room_id"], {"status": "Occupied"})
    booking["status"] = "Checked-In"
    _send_booking_notification("GUEST_CHECKED_IN", booking)
    return True, f"Guest {booking['guest_name']} checked into room #{booking['room_number']}."


def check_out_booking(booking_id: str) -> tuple[bool, str]:
    """Mark a Checked-In booking as Checked-Out and set room status to Cleaning."""
    booking = db.get_booking_by_id(booking_id)
    if not booking:
        return False, "Reservation not found."
    if booking.get("status") != "Checked-In":
        return False, "Only Checked-In reservations can be checked out."

    db.update_booking_status(booking_id, "Checked-Out")
    db.update_room(booking["room_id"], {"status": "Cleaning"})
    booking["status"] = "Checked-Out"
    _send_booking_notification("GUEST_CHECKED_OUT", booking)
    return (
        True,
        f"Checked out {booking['guest_name']}. Room #{booking['room_number']} marked for Cleaning.",
    )


def admin_set_booking_status(booking_id: str, new_status: str) -> tuple[bool, str]:
    """Allow an administrator to update any reservation's status."""
    if new_status not in Config.BOOKING_STATUSES:
        return False, "Invalid booking status."
    booking = db.get_booking_by_id(booking_id)
    if not booking:
        return False, "Reservation not found."

    db.update_booking_status(booking_id, new_status)
    if new_status == "Checked-In":
        db.update_room(booking["room_id"], {"status": "Occupied"})
    elif new_status == "Checked-Out":
        db.update_room(booking["room_id"], {"status": "Cleaning"})
    elif new_status == "Cancelled":
        room = db.get_room_by_id(booking["room_id"])
        if room and room.get("status") == "Occupied":
            db.update_room(booking["room_id"], {"status": "Available"})

    booking["status"] = new_status
    _send_booking_notification(f"BOOKING_{new_status.upper().replace('-', '_')}", booking)
    return True, f"Reservation {booking_id} updated to {new_status}."
