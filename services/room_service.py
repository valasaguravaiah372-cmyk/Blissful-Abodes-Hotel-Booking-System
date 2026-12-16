"""Room management, search, and availability filtering for Blissful Abodes."""

from datetime import datetime, timezone
import uuid
from config import Config
from database import dynamodb
from services.booking_service import is_room_available_for_dates
from services.security import is_safe_image_url, parse_iso_date


def get_featured_rooms(limit: int = 6) -> list[dict]:
    """Return top rooms for the homepage showcase."""
    rooms = dynamodb.list_rooms()
    available = [r for r in rooms if r.get("status") != "Maintenance"]
    available.sort(key=lambda r: float(r.get("price_per_night", 0)))
    return available[:limit]


def search_rooms(
    check_in: str = "",
    check_out: str = "",
    category: str = "",
    guests: str = "",
    max_price: str = "",
    search: str = "",
) -> tuple[list[dict], str | None]:
    """Filter hotel rooms by category, capacity, price, keyword, and date availability."""
    rooms = dynamodb.list_rooms()
    warning = None

    start_date = parse_iso_date(check_in) if check_in else None
    end_date = parse_iso_date(check_out) if check_out else None

    if (check_in or check_out) and (not start_date or not end_date or end_date <= start_date):
        warning = "Invalid date range ignored. Ensure check-out is after check-in."
        start_date = None
        end_date = None

    try:
        min_guests = int(guests) if guests else 0
    except ValueError:
        min_guests = 0

    try:
        price_cap = float(max_price) if max_price else None
    except ValueError:
        price_cap = None

    keyword = (search or "").strip().lower()
    category_clean = (category or "").strip()

    filtered = []
    for room in rooms:
        if room.get("status") == "Maintenance":
            continue
        if category_clean and room.get("category") != category_clean:
            continue
        if min_guests and int(room.get("capacity", 0)) < min_guests:
            continue
        if price_cap is not None and float(room.get("price_per_night", 0)) > price_cap:
            continue
        if keyword:
            haystack = " ".join(
                [
                    str(room.get("name", "")),
                    str(room.get("category", "")),
                    str(room.get("description", "")),
                    str(room.get("bed_type", "")),
                    " ".join(room.get("amenities", [])),
                ]
            ).lower()
            if keyword not in haystack:
                continue

        if start_date and end_date:
            available, _ = is_room_available_for_dates(
                room["room_id"], start_date.isoformat(), end_date.isoformat()
            )
            if not available:
                continue

        filtered.append(room)

    filtered.sort(key=lambda r: float(r.get("price_per_night", 0)))
    return filtered, warning


def get_room(room_id: str) -> dict | None:
    """Fetch a single room by ID."""
    return dynamodb.get_room_by_id(room_id)


def get_all_rooms() -> list[dict]:
    """Fetch all rooms sorted by room number."""
    rooms = dynamodb.list_rooms()
    rooms.sort(key=lambda r: str(r.get("room_number", "")))
    return rooms


def _validate_room_payload(form_data: dict) -> tuple[bool, str, dict | None]:
    """Validate and normalize room creation/update input."""
    room_number = (form_data.get("room_number") or "").strip()
    name = (form_data.get("name") or "").strip()
    category = (form_data.get("category") or "").strip()
    bed_type = (form_data.get("bed_type") or "").strip()
    status = (form_data.get("status") or "Available").strip()
    image_url = (form_data.get("image_url") or "room-standard.svg").strip()
    description = (form_data.get("description") or "").strip()
    raw_amenities = form_data.get("amenities") or ""

    if not room_number or len(room_number) > 12:
        return False, "Room number is required (max 12 characters).", None
    if len(name) < 3 or len(name) > 80:
        return False, "Suite name must be between 3 and 80 characters.", None
    if category not in Config.ROOM_CATEGORIES:
        return False, "Invalid room category selected.", None
    if status not in Config.ROOM_STATUSES:
        return False, "Invalid room status selected.", None
    if not bed_type:
        return False, "Bed type is required.", None
    if not is_safe_image_url(image_url):
        return False, "Image must be a valid local image filename or http(s) URL.", None
    if len(description) < 10:
        return False, "Please provide a room description (at least 10 characters).", None

    try:
        price = round(float(form_data.get("price_per_night", 0)), 2)
        capacity = int(form_data.get("capacity", 0))
        size_sqft = int(form_data.get("size_sqft", 0))
    except (TypeError, ValueError):
        return False, "Price, capacity, and size must be valid numbers.", None

    if price < 50 or price > 500000:
        return False, "Nightly rate must be between 50 and 500,000.", None
    if capacity < 1 or capacity > 12:
        return False, "Guest capacity must be between 1 and 12.", None
    if size_sqft < 120 or size_sqft > 20000:
        return False, "Room size must be between 120 and 20,000 sq ft.", None

    amenities = [a.strip() for a in raw_amenities.split(",") if a.strip()]
    if not amenities:
        amenities = ["Free Wi-Fi", "Climate Control", "Luxury Linens"]

    return True, "Valid", {
        "room_number": room_number,
        "name": name,
        "category": category,
        "price_per_night": price,
        "capacity": capacity,
        "bed_type": bed_type,
        "size_sqft": size_sqft,
        "status": status,
        "image_url": image_url,
        "amenities": amenities,
        "description": description,
    }


def add_room(form_data: dict) -> tuple[bool, str]:
    """Create a new hotel room in DynamoDB."""
    ok, msg, payload = _validate_room_payload(form_data)
    if not ok or payload is None:
        return False, msg

    existing = dynamodb.get_room_by_number(payload["room_number"])
    if existing:
        return False, f"Room #{payload['room_number']} already exists."

    payload["room_id"] = f"RM-{uuid.uuid4().hex[:8].upper()}"
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    dynamodb.create_room(payload)
    return True, f"Room #{payload['room_number']} ({payload['name']}) added."


def edit_room(room_id: str, form_data: dict) -> tuple[bool, str]:
    """Update an existing room in DynamoDB."""
    room = dynamodb.get_room_by_id(room_id)
    if not room:
        return False, "Room not found."

    ok, msg, payload = _validate_room_payload(form_data)
    if not ok or payload is None:
        return False, msg

    existing_num = dynamodb.get_room_by_number(payload["room_number"])
    if existing_num and existing_num.get("room_id") != room_id:
        return False, f"Another room already uses number #{payload['room_number']}."

    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    dynamodb.update_room(room_id, payload)
    return True, f"Room #{payload['room_number']} updated successfully."


def change_room_status(room_id: str, new_status: str) -> tuple[bool, str]:
    """Update room housekeeping or availability status."""
    if new_status not in Config.ROOM_STATUSES:
        return False, "Invalid room status."
    room = dynamodb.get_room_by_id(room_id)
    if not room:
        return False, "Room not found."

    dynamodb.update_room(
        room_id,
        {
            "status": new_status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return True, f"Room #{room['room_number']} status updated to {new_status}."


def remove_room(room_id: str) -> tuple[bool, str]:
    """Delete a room if it has no active bookings."""
    room = dynamodb.get_room_by_id(room_id)
    if not room:
        return False, "Room not found."

    room_bookings = dynamodb.list_bookings_by_room(room_id)
    active = [b for b in room_bookings if b.get("status") in ("Confirmed", "Checked-In")]
    if active:
        return False, "Cannot delete a room that has active or upcoming reservations."

    dynamodb.delete_room_by_id(room_id)
    return True, f"Room #{room['room_number']} deleted."
