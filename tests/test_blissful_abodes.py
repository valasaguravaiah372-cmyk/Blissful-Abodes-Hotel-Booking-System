"""End-to-end Flask test suite covering Guest, Staff, Admin, CSRF, RBAC, and overlap logic."""

from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError, NoCredentialsError
from app import create_app
from config import Config
from database import dynamodb
from services.security import hash_password

CSRF_PATTERN = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


class InMemoryDynamoStore:
    """Deterministic in-memory replacement for database.dynamodb during tests."""

    def __init__(self):
        self.users = {}
        self.rooms = {}
        self.bookings = {}
        self.sns_events = []
        self._seed()

    def _seed(self):
        self.users = {
            "USR-ADMIN1": {
                "user_id": "USR-ADMIN1",
                "full_name": "Eleanor Vance",
                "email": "admin@blissfulabodes.com",
                "phone": "+1 800 555 0101",
                "password_hash": hash_password("Admin@1234"),
                "role": "admin",
                "is_active": True,
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            "USR-STAFF1": {
                "user_id": "USR-STAFF1",
                "full_name": "Marcus Sterling",
                "email": "staff@blissfulabodes.com",
                "phone": "+1 800 555 0102",
                "password_hash": hash_password("Staff@1234"),
                "role": "staff",
                "is_active": True,
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            "USR-GUEST1": {
                "user_id": "USR-GUEST1",
                "full_name": "Sophia Carter",
                "email": "guest@blissfulabodes.com",
                "phone": "+1 800 555 0103",
                "password_hash": hash_password("Guest@1234"),
                "role": "guest",
                "is_active": True,
                "created_at": "2026-01-01T00:00:00+00:00",
            },
        }
        self.rooms = {
            "RM-101": {
                "room_id": "RM-101",
                "room_number": "101",
                "name": "Serenity King Room",
                "category": "Standard",
                "price_per_night": 200.0,
                "capacity": 2,
                "bed_type": "King Bed",
                "size_sqft": 380,
                "status": "Available",
                "image_url": "room-standard.svg",
                "amenities": ["Wi-Fi", "Rain Shower"],
                "description": "Sunlit king room with warm oak paneling.",
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            "RM-201": {
                "room_id": "RM-201",
                "room_number": "201",
                "name": "Azure Ocean Deluxe",
                "category": "Deluxe",
                "price_per_night": 350.0,
                "capacity": 4,
                "bed_type": "Two Queen Beds",
                "size_sqft": 550,
                "status": "Available",
                "image_url": "room-deluxe.svg",
                "amenities": ["Ocean Balcony", "Breakfast"],
                "description": "Deluxe ocean-view suite with private balcony.",
                "created_at": "2026-01-01T00:00:00+00:00",
            },
        }

    # Users API
    def get_user_by_email(self, email):
        target = email.strip().lower()
        for u in self.users.values():
            if u["email"] == target:
                return deepcopy(u)
        return None

    def get_user_by_id(self, user_id):
        u = self.users.get(user_id)
        return deepcopy(u) if u else None

    def create_user(self, user_doc):
        self.users[user_doc["user_id"]] = deepcopy(user_doc)
        return user_doc

    def list_users(self):
        return [deepcopy(u) for u in self.users.values()]

    def update_user_status(self, user_id, is_active):
        self.users[user_id]["is_active"] = bool(is_active)
        return True

    def update_user_profile(self, user_id, updates):
        if user_id not in self.users:
            return None
        self.users[user_id].update(deepcopy(updates))
        return deepcopy(self.users[user_id])

    def delete_user_by_id(self, user_id):
        self.users.pop(user_id, None)
        return True

    # Rooms API
    def list_rooms(self):
        return [deepcopy(r) for r in self.rooms.values()]

    def get_room_by_id(self, room_id):
        r = self.rooms.get(room_id)
        return deepcopy(r) if r else None

    def get_room_by_number(self, room_number):
        for r in self.rooms.values():
            if r["room_number"] == str(room_number).strip():
                return deepcopy(r)
        return None

    def create_room(self, room_doc):
        self.rooms[room_doc["room_id"]] = deepcopy(room_doc)
        return room_doc

    def update_room(self, room_id, updates):
        if room_id not in self.rooms:
            return None
        self.rooms[room_id].update(deepcopy(updates))
        return deepcopy(self.rooms[room_id])

    def delete_room_by_id(self, room_id):
        self.rooms.pop(room_id, None)
        return True

    # Bookings API
    def list_bookings(self):
        return [deepcopy(b) for b in self.bookings.values()]

    def list_bookings_by_user(self, user_id):
        return [deepcopy(b) for b in self.bookings.values() if b["user_id"] == user_id]

    def list_bookings_by_room(self, room_id):
        return [deepcopy(b) for b in self.bookings.values() if b["room_id"] == room_id]

    def get_booking_by_id(self, booking_id):
        b = self.bookings.get(booking_id)
        return deepcopy(b) if b else None

    def create_booking(self, booking_doc):
        self.bookings[booking_doc["booking_id"]] = deepcopy(booking_doc)
        return booking_doc

    def update_booking_status(self, booking_id, status):
        if booking_id not in self.bookings:
            return None
        self.bookings[booking_id]["status"] = status
        return deepcopy(self.bookings[booking_id])

    def verify_dynamodb_connection(self, auto_create_tables=False):
        return True, "AWS DynamoDB Connected Successfully"


class BlissfulAbodesTestCase(unittest.TestCase):
    """Comprehensive test suite for all Blissful Abodes user workflows and security."""

    def setUp(self):
        self.store = InMemoryDynamoStore()
        self.patchers = [
            patch.object(dynamodb, "get_user_by_email", self.store.get_user_by_email),
            patch.object(dynamodb, "get_user_by_id", self.store.get_user_by_id),
            patch.object(dynamodb, "create_user", self.store.create_user),
            patch.object(dynamodb, "list_users", self.store.list_users),
            patch.object(dynamodb, "update_user_status", self.store.update_user_status),
            patch.object(dynamodb, "update_user_profile", self.store.update_user_profile),
            patch.object(dynamodb, "delete_user_by_id", self.store.delete_user_by_id),
            patch.object(dynamodb, "list_rooms", self.store.list_rooms),
            patch.object(dynamodb, "get_room_by_id", self.store.get_room_by_id),
            patch.object(dynamodb, "get_room_by_number", self.store.get_room_by_number),
            patch.object(dynamodb, "create_room", self.store.create_room),
            patch.object(dynamodb, "update_room", self.store.update_room),
            patch.object(dynamodb, "delete_room_by_id", self.store.delete_room_by_id),
            patch.object(dynamodb, "list_bookings", self.store.list_bookings),
            patch.object(dynamodb, "list_bookings_by_user", self.store.list_bookings_by_user),
            patch.object(dynamodb, "list_bookings_by_room", self.store.list_bookings_by_room),
            patch.object(dynamodb, "get_booking_by_id", self.store.get_booking_by_id),
            patch.object(dynamodb, "create_booking", self.store.create_booking),
            patch.object(dynamodb, "update_booking_status", self.store.update_booking_status),
            patch.object(dynamodb, "verify_dynamodb_connection", self.store.verify_dynamodb_connection),
            patch(
                "services.booking_service._send_booking_notification",
                side_effect=lambda event, booking: self.store.sns_events.append((event, booking["booking_id"])),
            ),
        ]
        for p in self.patchers:
            p.start()

        self.app = create_app("development")
        self.app.config["TESTING"] = True
        self.app.config["WTF_CSRF_ENABLED"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        for p in self.patchers:
            p.stop()

    def _get_csrf(self, path="/login"):
        resp = self.client.get(path)
        match = CSRF_PATTERN.search(resp.data.decode("utf-8"))
        self.assertIsNotNone(match, f"Expected CSRF token on {path}")
        return match.group(1)

    def _post_with_csrf(self, url, data=None, form_page="/login", follow_redirects=True):
        payload = dict(data or {})
        payload["csrf_token"] = self._get_csrf(form_page)
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def _login(self, url, email, password):
        return self._post_with_csrf(
            url,
            data={"email": email, "password": password},
            form_page=url,
            follow_redirects=True,
        )

    def test_public_homepage_health_and_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Serenity King Room", resp.data)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.get_json()["status"], "ok")

        resp_deluxe = self.client.get("/rooms?category=Deluxe&max_price=400")
        self.assertEqual(resp_deluxe.status_code, 200)
        self.assertIn(b"Azure Ocean Deluxe", resp_deluxe.data)
        self.assertNotIn(b"Serenity King Room", resp_deluxe.data)

    def test_csrf_blocks_unprotected_post(self):
        resp = self.client.post(
            "/login",
            data={"email": "guest@blissfulabodes.com", "password": "Guest@1234"},
        )
        self.assertEqual(resp.status_code, 403)

    def test_guest_registration_and_profile_management(self):
        bad_resp = self._post_with_csrf(
            "/register",
            data={
                "full_name": "Liam Reid",
                "email": "liam@example.com",
                "phone": "+1 555 222 3333",
                "password": "Password123",
                "confirm_password": "Mismatch123",
            },
            form_page="/register",
        )
        self.assertIn(b"Passwords do not match", bad_resp.data)

        ok_resp = self._post_with_csrf(
            "/register",
            data={
                "full_name": "Liam Reid",
                "email": "liam@example.com",
                "phone": "+1 555 222 3333",
                "password": "Password123",
                "confirm_password": "Password123",
            },
            form_page="/register",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn(b"Account created successfully", ok_resp.data)

        saved_user = self.store.get_user_by_email("liam@example.com")
        self.assertIsNotNone(saved_user)
        self.assertTrue(saved_user["password_hash"].startswith("pbkdf2:sha256:"))

        # Sign in and test Profile update + Password change
        self._login("/login", "liam@example.com", "Password123")
        prof_resp = self._post_with_csrf(
            "/profile",
            data={"full_name": "Liam J. Reid", "phone": "+1 555 888 9999"},
            form_page="/profile",
        )
        self.assertIn(b"Profile updated successfully", prof_resp.data)
        self.assertEqual(self.store.get_user_by_email("liam@example.com")["full_name"], "Liam J. Reid")

        pwd_resp = self._post_with_csrf(
            "/profile/password",
            data={
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
            form_page="/profile",
        )
        self.assertIn(b"password has been updated", pwd_resp.data)

        self.client.get("/logout")
        fail_login = self._login("/login", "liam@example.com", "Password123")
        self.assertIn(b"Invalid email or password", fail_login.data)
        ok_login = self._login("/login", "liam@example.com", "NewPassword456")
        self.assertIn(b"Welcome back", ok_login.data)

    def test_role_based_access_control(self):
        wrong_portal = self._login("/admin/login", "guest@blissfulabodes.com", "Guest@1234")
        self.assertIn(b"Access denied", wrong_portal.data)

        self._login("/login", "guest@blissfulabodes.com", "Guest@1234")
        self.assertEqual(self.client.get("/staff/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 403)

        self.client.get("/logout")
        self._login("/staff/login", "staff@blissfulabodes.com", "Staff@1234")
        self.assertEqual(self.client.get("/staff/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/admin/rooms").status_code, 403)

    def test_booking_confirmation_duplicate_overlap_and_cancellation(self):
        self._login("/login", "guest@blissfulabodes.com", "Guest@1234")
        check_in = (date.today() + timedelta(days=5)).isoformat()
        check_out = (date.today() + timedelta(days=8)).isoformat()

        # 1. Valid 3-night booking redirects to confirmation receipt
        resp = self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": check_in, "check_out": check_out, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Official Reservation Confirmation", resp.data)
        self.assertEqual(len(self.store.bookings), 1)
        booking = next(iter(self.store.bookings.values()))
        self.assertEqual(booking["total_price"], round(3 * 200 * (1 + Config.TAX_RATE), 2))
        self.assertEqual(self.store.sns_events[-1][0], "BOOKING_CONFIRMED")

        # 2. Exact duplicate submission must be blocked
        dup_resp = self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": check_in, "check_out": check_out, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        self.assertIn(b"Duplicate reservation blocked", dup_resp.data)

        # 3. Overlapping dates must be rejected
        overlap_in = (date.today() + timedelta(days=6)).isoformat()
        overlap_out = (date.today() + timedelta(days=9)).isoformat()
        overlap_resp = self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": overlap_in, "check_out": overlap_out, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        self.assertIn(b"already reserved", overlap_resp.data)
        self.assertEqual(len(self.store.bookings), 1)

        # 4. Back-to-back check-in on existing check-out date must succeed
        next_out = (date.today() + timedelta(days=10)).isoformat()
        b2b_resp = self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": check_out, "check_out": next_out, "guests_count": "1"},
            form_page="/rooms/RM-101",
        )
        self.assertIn(b"Official Reservation Confirmation", b2b_resp.data)
        self.assertEqual(len(self.store.bookings), 2)

        # 5. Cancel first booking and re-book those dates
        cancel_resp = self._post_with_csrf(
            f"/bookings/{booking['booking_id']}/cancel",
            form_page="/my-bookings",
        )
        self.assertIn(b"has been cancelled", cancel_resp.data)
        self.assertEqual(self.store.sns_events[-1][0], "BOOKING_CANCELLED")

        rebook_resp = self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": check_in, "check_out": check_out, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        self.assertIn(b"Official Reservation Confirmation", rebook_resp.data)

    def test_staff_checkin_checkout_and_room_status(self):
        self._login("/login", "guest@blissfulabodes.com", "Guest@1234")
        check_in = date.today().isoformat()
        check_out = (date.today() + timedelta(days=2)).isoformat()
        self._post_with_csrf(
            "/rooms/RM-201/book",
            data={"check_in": check_in, "check_out": check_out, "guests_count": "2"},
            form_page="/rooms/RM-201",
        )
        booking_id = next(iter(self.store.bookings.keys()))
        self.client.get("/logout")

        self._login("/staff/login", "staff@blissfulabodes.com", "Staff@1234")
        ci_resp = self._post_with_csrf(
            f"/staff/bookings/{booking_id}/checkin",
            form_page="/staff/dashboard",
        )
        self.assertIn(b"checked into room #201", ci_resp.data)
        self.assertEqual(self.store.bookings[booking_id]["status"], "Checked-In")
        self.assertEqual(self.store.rooms["RM-201"]["status"], "Occupied")

        co_resp = self._post_with_csrf(
            f"/staff/bookings/{booking_id}/checkout",
            form_page="/staff/dashboard",
        )
        self.assertIn(b"marked for Cleaning", co_resp.data)
        self.assertEqual(self.store.bookings[booking_id]["status"], "Checked-Out")
        self.assertEqual(self.store.rooms["RM-201"]["status"], "Cleaning")

        st_resp = self._post_with_csrf(
            "/staff/rooms/RM-201/status",
            data={"status": "Available"},
            form_page="/staff/dashboard",
        )
        self.assertIn(b"status updated to Available", st_resp.data)
        self.assertEqual(self.store.rooms["RM-201"]["status"], "Available")

    def test_admin_room_user_and_analytics_flows(self):
        self._login("/admin/login", "admin@blissfulabodes.com", "Admin@1234")

        # Unsafe image URL rejected
        bad_img_resp = self._post_with_csrf(
            "/admin/rooms/add",
            data={
                "room_number": "406",
                "name": "Bad Image Suite",
                "category": "Standard",
                "price_per_night": "200",
                "capacity": "2",
                "bed_type": "King Bed",
                "size_sqft": "400",
                "status": "Available",
                "image_url": "javascript:alert(1)",
                "amenities": "Wi-Fi",
                "description": "Testing unsafe image validation check.",
            },
            form_page="/admin/rooms",
        )
        self.assertIn(b"Image must be a valid local image filename", bad_img_resp.data)

        # Valid Add Room
        add_resp = self._post_with_csrf(
            "/admin/rooms/add",
            data={
                "room_number": "405",
                "name": "Emerald Presidential Suite",
                "category": "Presidential Suite",
                "price_per_night": "880",
                "capacity": "4",
                "bed_type": "Canopy King",
                "size_sqft": "1400",
                "status": "Available",
                "image_url": "room-presidential.svg",
                "amenities": "Butler, Private Terrace",
                "description": "Grand presidential penthouse overlooking Azure Bay.",
            },
            form_page="/admin/rooms",
        )
        self.assertIn(b"Emerald Presidential Suite", add_resp.data)
        created_room = self.store.get_room_by_number("405")
        self.assertIsNotNone(created_room)

        # Edit Room
        edit_resp = self._post_with_csrf(
            f"/admin/rooms/{created_room['room_id']}/update",
            data={
                "room_number": "405",
                "name": "Emerald Royal Penthouse",
                "category": "Presidential Suite",
                "price_per_night": "920",
                "capacity": "4",
                "bed_type": "Canopy King",
                "size_sqft": "1400",
                "status": "Available",
                "image_url": "room-presidential.svg",
                "amenities": "Butler, Private Terrace",
                "description": "Grand presidential penthouse overlooking Azure Bay.",
            },
            form_page="/admin/rooms",
        )
        self.assertIn(b"Emerald Royal Penthouse", edit_resp.data)

        # Add Staff Account & Toggle Status
        staff_resp = self._post_with_csrf(
            "/admin/users/add-staff",
            data={
                "full_name": "Clara Frontdesk",
                "email": "clara@blissfulabodes.com",
                "phone": "+1 555 987 6543",
                "role": "staff",
                "password": "StaffPassword9",
            },
            form_page="/admin/users",
        )
        self.assertIn(b"clara@blissfulabodes.com", staff_resp.data)
        clara = self.store.get_user_by_email("clara@blissfulabodes.com")
        self.assertTrue(clara["is_active"])

        self._post_with_csrf(
            f"/admin/users/{clara['user_id']}/toggle",
            form_page="/admin/users",
        )
        self.assertFalse(self.store.get_user_by_email("clara@blissfulabodes.com")["is_active"])

        # Delete Room
        del_resp = self._post_with_csrf(
            f"/admin/rooms/{created_room['room_id']}/delete",
            form_page="/admin/rooms",
        )
        self.assertIn(b"deleted", del_resp.data)
        self.assertIsNone(self.store.get_room_by_number("405"))

        # Admin Dashboard renders analytics and chart container
        dash_resp = self.client.get("/admin/dashboard")
        self.assertEqual(dash_resp.status_code, 200)
        self.assertIn(b"Admin Dashboard &amp; Revenue Analytics", dash_resp.data)

    def test_dynamodb_error_messages_and_admin_login_warning(self):
        # Verify real error translation never reports fake success
        no_creds_msg = dynamodb.get_friendly_dynamodb_error(NoCredentialsError())
        self.assertIn("AWS credentials not found", no_creds_msg)
        self.assertNotIn("Connected Successfully", no_creds_msg)

        missing_tbl_err = ClientError(
            {"Error": {"Code": "ResourceNotFoundException", "Message": "Missing"}},
            "DescribeTable",
        )
        self.assertIn("python -m database.seed_data", dynamodb.get_friendly_dynamodb_error(missing_tbl_err))

        # Verify /admin/login shows the real status message when DB fails
        with patch.object(
            dynamodb,
            "verify_dynamodb_connection",
            return_value=(False, no_creds_msg),
        ):
            resp = self.client.get("/admin/login")
            self.assertEqual(resp.status_code, 200)
            self.assertIn(b"AWS credentials not found", resp.data)
            self.assertNotIn(b"AWS DynamoDB Connected Successfully", resp.data)

        # Verify /admin/login shows connected message only when verify_dynamodb_connection is True
        ok_resp = self.client.get("/admin/login")
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn(b"AWS DynamoDB Connected Successfully", ok_resp.data)

    def test_about_contact_favicon_revenue_and_production_guard(self):
        # Public About, Contact, and Favicon
        self.assertEqual(self.client.get("/about").status_code, 200)
        self.assertEqual(self.client.get("/contact").status_code, 200)
        self.assertEqual(self.client.get("/favicon.ico").status_code, 302)

        contact_resp = self._post_with_csrf(
            "/contact",
            data={
                "name": "Aria Patel",
                "email": "aria@example.com",
                "subject": "Airport Pickup Inquiry",
                "message": "Could you arrange an airport transfer for Friday evening?",
            },
            form_page="/contact",
        )
        self.assertEqual(contact_resp.status_code, 200)
        self.assertIn(b"Thank you for reaching out", contact_resp.data)

        # Revenue calculation excludes cancelled bookings
        self._login("/login", "guest@blissfulabodes.com", "Guest@1234")
        ci1 = (date.today() + timedelta(days=12)).isoformat()
        co1 = (date.today() + timedelta(days=14)).isoformat()
        self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": ci1, "check_out": co1, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        ci2 = (date.today() + timedelta(days=15)).isoformat()
        co2 = (date.today() + timedelta(days=17)).isoformat()
        self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": ci2, "check_out": co2, "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        booking_ids = list(self.store.bookings.keys())
        self._post_with_csrf(
            f"/bookings/{booking_ids[1]}/cancel",
            form_page="/my-bookings",
        )
        self.client.get("/logout")

        self._login("/admin/login", "admin@blissfulabodes.com", "Admin@1234")
        dash_resp = self.client.get("/admin/dashboard")
        expected_rev = f"{round(2 * 200 * (1 + Config.TAX_RATE), 2):.2f}".encode()
        self.assertIn(expected_rev, dash_resp.data)
        self.assertIn(b"1 cancelled reservations", dash_resp.data)

        # Production config rejects weak SECRET_KEY
        from config import ProductionConfig

        with patch.object(ProductionConfig, "SECRET_KEY", "dev-only-change-before-production"):
            with self.assertRaises(RuntimeError):
                create_app("production")

        prod_app = create_app("production")
        self.assertFalse(prod_app.config["DEBUG"])

        # IAM policy file is valid JSON and matches Hotels_* tables
        policy_path = Path(__file__).resolve().parent.parent / "deploy" / "iam-policy.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        policy_text = json.dumps(policy)
        self.assertIn("Hotels_Users", policy_text)
        self.assertIn("Hotels_Rooms", policy_text)
        self.assertIn("Hotels_Bookings", policy_text)

    def test_sns_email_admin_alert_and_sms_helpers(self):
        from services import sns_service

        sns_service._dispatched_events.clear()
        self.assertEqual(sns_service.normalize_e164_phone("9876543210"), "+919876543210")
        self.assertEqual(sns_service.normalize_e164_phone("+1 800 555 0103"), "+18005550103")
        self.assertIsNone(sns_service.normalize_e164_phone("123"))

        fake_client = unittest.mock.MagicMock()
        fake_client.publish.return_value = {"MessageId": "msg-123"}
        fake_aws = {
            "aws_default_region": "ap-southeast-2",
            "aws_access_key_id": "",
            "aws_secret_access_key": "",
            "sns_topic_arn": "arn:aws:sns:ap-southeast-2:123456789012:BlissfulabodesNotifications",
            "sns_enabled": True,
            "sns_sms_enabled": True,
            "admin_email": "admin@blissfulabodes.com",
        }
        with patch.object(sns_service, "reload_aws_settings", return_value=fake_aws), patch.object(
            sns_service, "get_sns_client", return_value=fake_client
        ):
            msg_id = sns_service.publish_booking_event(
                "BOOKING_CONFIRMED",
                {
                    "booking_id": "BK-TEST01",
                    "guest_name": "Sophia",
                    "room_name": "Deluxe",
                    "room_number": "201",
                    "total_price": 500.0,
                },
            )
            # Duplicate dispatch for same event_type + booking_id is blocked
            dup_msg_id = sns_service.publish_booking_event(
                "BOOKING_CONFIRMED",
                {"booking_id": "BK-TEST01", "guest_name": "Sophia", "room_name": "Deluxe", "total_price": 500.0},
            )
            admin_id = sns_service.publish_admin_alert("New Booking", "Details here", dedup_id="BK-TEST01")
            dup_admin_id = sns_service.publish_admin_alert("New Booking", "Details here", dedup_id="BK-TEST01")
            sms_id = sns_service.send_sms_notification("+919876543210", "Booking confirmed")

        self.assertEqual(msg_id, "msg-123")
        self.assertIsNone(dup_msg_id)
        self.assertEqual(admin_id, "msg-123")
        self.assertIsNone(dup_admin_id)
        self.assertEqual(sms_id, "msg-123")
        self.assertEqual(fake_client.publish.call_count, 3)

        # Failed booking (invalid dates / overlap) triggers ZERO notifications
        self._login("/login", "guest@blissfulabodes.com", "Guest@1234")
        events_before = len(self.store.sns_events)
        self._post_with_csrf(
            "/rooms/RM-101/book",
            data={"check_in": "2020-01-01", "check_out": "2020-01-03", "guests_count": "2"},
            form_page="/rooms/RM-101",
        )
        self.assertEqual(len(self.store.sns_events), events_before)


if __name__ == "__main__":
    unittest.main()
