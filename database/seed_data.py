"""Database schema initializer and idempotent sample hotel data seeder."""

from datetime import date, datetime, timedelta, timezone
import sys
from config import Config, reload_runtime_settings
from database import repository as db
from services.security import hash_password


def build_sample_users(now_iso: str | None = None) -> list[dict]:
    """Build default Admin, Staff, and Guest accounts for empty databases."""
    ts = now_iso or datetime.now(timezone.utc).isoformat()
    return [
        {
            "user_id": "USR-ADMIN001",
            "full_name": "Eleanor Vance",
            "email": Config.DEFAULT_ADMIN_EMAIL,
            "phone": "+1 800 555 0101",
            "password_hash": hash_password(Config.DEFAULT_ADMIN_PASSWORD),
            "role": "admin",
            "is_active": True,
            "created_at": ts,
        },
        {
            "user_id": "USR-STAFF001",
            "full_name": "Marcus Sterling",
            "email": "staff@blissfulabodes.com",
            "phone": "+1 800 555 0102",
            "password_hash": hash_password("Staff@1234"),
            "role": "staff",
            "is_active": True,
            "created_at": ts,
        },
        {
            "user_id": "USR-GUEST001",
            "full_name": "Sophia Carter",
            "email": "guest@blissfulabodes.com",
            "phone": "+1 800 555 0103",
            "password_hash": hash_password("Guest@1234"),
            "role": "guest",
            "is_active": True,
            "created_at": ts,
        },
    ]


def build_sample_rooms(now_iso: str | None = None) -> list[dict]:
    """Build default sample luxury suites."""
    ts = now_iso or datetime.now(timezone.utc).isoformat()
    return [
        {
            "room_id": "RM-STD101",
            "room_number": "101",
            "name": "Serenity King Room",
            "category": "Standard",
            "price_per_night": 195.00,
            "capacity": 2,
            "bed_type": "King Bed",
            "size_sqft": 380,
            "status": "Available",
            "image_url": "room-standard.svg",
            "amenities": ["Egyptian Cotton Linens", "Rain Shower", "High-Speed Wi-Fi", "Nespresso Machine"],
            "description": "Sunlit sanctuary with warm oak paneling, plush king bedding, and peaceful courtyard views.",
            "created_at": ts,
        },
        {
            "room_id": "RM-DLX201",
            "room_number": "201",
            "name": "Azure Ocean Deluxe",
            "category": "Deluxe",
            "price_per_night": 310.00,
            "capacity": 2,
            "bed_type": "King Bed",
            "size_sqft": 510,
            "status": "Available",
            "image_url": "room-deluxe.svg",
            "amenities": ["Private Ocean Balcony", "Soaking Tub", "Smart Room Controls", "Complimentary Breakfast"],
            "description": "Wake up to panoramic coastal sunrises from your private balcony with Italian marble bath finishes.",
            "created_at": ts,
        },
        {
            "room_id": "RM-DLX202",
            "room_number": "202",
            "name": "Twilight Double Deluxe",
            "category": "Deluxe",
            "price_per_night": 340.00,
            "capacity": 4,
            "bed_type": "Two Queen Beds",
            "size_sqft": 560,
            "status": "Available",
            "image_url": "room-deluxe.svg",
            "amenities": ["Ocean Terrace", "Two Queen Beds", "Minibar", "24/7 Room Service"],
            "description": "Spacious coastal retreat ideal for families or friends seeking ocean breezes and refined comfort.",
            "created_at": ts,
        },
        {
            "room_id": "RM-EXE301",
            "room_number": "301",
            "name": "Skyline Executive Suite",
            "category": "Executive Suite",
            "price_per_night": 485.00,
            "capacity": 3,
            "bed_type": "King Bed + Lounge",
            "size_sqft": 790,
            "status": "Occupied",
            "image_url": "room-executive.svg",
            "amenities": ["Separate Living Lounge", "Executive Club Access", "Private Workspace", "Chauffeur Transfer"],
            "description": "Corner executive suite featuring a private walnut salon, panoramic bay windows, and club lounge privileges.",
            "created_at": ts,
        },
        {
            "room_id": "RM-PRS401",
            "room_number": "401",
            "name": "The Royal Horizon Presidential Suite",
            "category": "Presidential Suite",
            "price_per_night": 950.00,
            "capacity": 4,
            "bed_type": "Canopy King + Guest Suite",
            "size_sqft": 1450,
            "status": "Available",
            "image_url": "room-presidential.svg",
            "amenities": ["Dedicated Butler", "Wraparound Terrace", "Private Dining Room", "In-Suite Spa Bath"],
            "description": "Our crown-jewel penthouse with vaulted ceilings, crystal chandelier, dining salon, and sweeping ocean vistas.",
            "created_at": ts,
        },
        {
            "room_id": "RM-VLA501",
            "room_number": "501",
            "name": "Lagoon Plunge Garden Villa",
            "category": "Garden Villa",
            "price_per_night": 760.00,
            "capacity": 6,
            "bed_type": "2 King Beds + Daybed",
            "size_sqft": 1220,
            "status": "Available",
            "image_url": "room-villa.svg",
            "amenities": ["Private Plunge Pool", "Tropical Courtyard", "Outdoor Rain Shower", "Teak Sun Deck"],
            "description": "Secluded two-bedroom garden villa opening directly onto your own heated plunge pool and lantern-lit patio.",
            "created_at": ts,
        },
    ]


def build_sample_bookings(now_iso: str | None = None) -> list[dict]:
    """Build initial sample bookings for dashboards."""
    ts = now_iso or datetime.now(timezone.utc).isoformat()
    today = date.today()
    return [
        {
            "booking_id": "BK-SAMPLE01",
            "user_id": "USR-GUEST001",
            "guest_name": "Sophia Carter",
            "guest_email": "guest@blissfulabodes.com",
            "room_id": "RM-EXE301",
            "room_number": "301",
            "room_name": "Skyline Executive Suite",
            "room_category": "Executive Suite",
            "check_in": (today - timedelta(days=1)).isoformat(),
            "check_out": (today + timedelta(days=2)).isoformat(),
            "nights": 3,
            "guests_count": 2,
            "nightly_rate": 485.00,
            "subtotal": 1455.00,
            "tax_amount": 174.60,
            "total_price": 1629.60,
            "special_requests": "High floor quiet corner",
            "status": "Checked-In",
            "created_at": ts,
        },
        {
            "booking_id": "BK-SAMPLE02",
            "user_id": "USR-GUEST001",
            "guest_name": "Sophia Carter",
            "guest_email": "guest@blissfulabodes.com",
            "room_id": "RM-DLX201",
            "room_number": "201",
            "room_name": "Azure Ocean Deluxe",
            "room_category": "Deluxe",
            "check_in": (today + timedelta(days=7)).isoformat(),
            "check_out": (today + timedelta(days=10)).isoformat(),
            "nights": 3,
            "guests_count": 2,
            "nightly_rate": 310.00,
            "subtotal": 930.00,
            "tax_amount": 111.60,
            "total_price": 1041.60,
            "special_requests": "Sunset champagne setup",
            "status": "Confirmed",
            "created_at": ts,
        },
    ]


def seed_all() -> int:
    """Create tables if missing on the active backend, insert idempotent sample records, and verify."""
    cfg = reload_runtime_settings()
    backend = cfg["db_backend"]
    print(f"Checking '{backend}' database connection and creating tables if needed...")
    try:
        created_tables = db.ensure_tables_exist()
    except Exception as exc:
        print(f"ERROR: {db.get_friendly_database_error(exc)}")
        return 1

    if created_tables:
        print(f"Verified/created tables: {', '.join(created_tables)}")
    else:
        print("All tables already exist.")

    now_iso = datetime.now(timezone.utc).isoformat()
    sample_users = build_sample_users(now_iso)
    sample_rooms = build_sample_rooms(now_iso)
    sample_bookings = build_sample_bookings(now_iso)

    users_added = 0
    for u in sample_users:
        if not db.get_user_by_email(u["email"]):
            db.create_user(u)
            users_added += 1
    print(f"Users seeded: {users_added} new (skipped {len(sample_users) - users_added} existing).")

    rooms_added = 0
    for r in sample_rooms:
        if not db.get_room_by_id(r["room_id"]):
            db.create_room(r)
            rooms_added += 1
    print(f"Rooms seeded: {rooms_added} new (skipped {len(sample_rooms) - rooms_added} existing).")

    bookings_added = 0
    for b in sample_bookings:
        if not db.get_booking_by_id(b["booking_id"]):
            db.create_booking(b)
            bookings_added += 1
    print(f"Bookings seeded: {bookings_added} new (skipped {len(sample_bookings) - bookings_added} existing).")

    ok, msg = db.verify_database_connection(auto_create_tables=False)
    print(f"Connection status: {msg}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(seed_all())
