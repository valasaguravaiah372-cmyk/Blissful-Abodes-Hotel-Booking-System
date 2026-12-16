"""Unified database repository supporting PostgreSQL (Neon Free), SQLite, and optional AWS DynamoDB."""

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
from config import reload_runtime_settings
from database import dynamodb

logger = logging.getLogger(__name__)
_schema_lock = threading.Lock()
_initialized_targets: set[tuple[str, str]] = set()

_USER_UPDATABLE_COLUMNS = {"full_name", "phone", "password_hash", "updated_at", "is_active", "role"}
_ROOM_UPDATABLE_COLUMNS = {
    "room_number",
    "name",
    "category",
    "price_per_night",
    "capacity",
    "bed_type",
    "size_sqft",
    "status",
    "image_url",
    "amenities",
    "description",
    "updated_at",
}


def get_active_backend() -> str:
    """Return active database backend: 'postgresql', 'sqlite', or 'dynamodb'."""
    return reload_runtime_settings()["db_backend"]


def _get_target_key() -> tuple[str, str]:
    """Identify the active database target for idempotent schema/seed tracking."""
    cfg = reload_runtime_settings()
    if cfg["db_backend"] == "postgresql":
        return ("postgresql", cfg["database_url"])
    if cfg["db_backend"] == "sqlite":
        return ("sqlite", cfg["sqlite_db_path"])
    return ("dynamodb", f"{cfg['aws_default_region']}:{cfg['users_table']}")


@contextmanager
def _sql_connection():
    """Open a PostgreSQL (psycopg) or SQLite connection cleanly."""
    cfg = reload_runtime_settings()
    backend = cfg["db_backend"]

    if backend == "postgresql":
        import psycopg
        from psycopg.rows import dict_row

        if not cfg["database_url"]:
            raise RuntimeError(
                "DATABASE_URL is not configured. Set DATABASE_URL (e.g., Neon PostgreSQL Free) "
                "or remove DB_BACKEND=postgresql to use the SQLite fallback."
            )
        conn = psycopg.connect(
            cfg["database_url"],
            connect_timeout=10,
            row_factory=dict_row,
        )
        try:
            yield backend, conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    db_path = Path(cfg["sqlite_db_path"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield "sqlite", conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ph(backend: str) -> str:
    """Return parameter placeholder for active SQL backend."""
    return "%s" if backend == "postgresql" else "?"


def _row_to_user(row) -> dict | None:
    """Normalize SQL user row to standard application user dict."""
    if row is None:
        return None
    d = dict(row)
    d["is_active"] = bool(d.get("is_active", True))
    return d


def _row_to_room(row) -> dict | None:
    """Normalize SQL room row (including JSON amenities) to room dict."""
    if row is None:
        return None
    d = dict(row)
    raw_amenities = d.get("amenities")
    if isinstance(raw_amenities, str):
        try:
            parsed = json.loads(raw_amenities)
            d["amenities"] = parsed if isinstance(parsed, list) else []
        except ValueError:
            d["amenities"] = [a.strip() for a in raw_amenities.split(",") if a.strip()]
    elif not isinstance(raw_amenities, list):
        d["amenities"] = []
    d["price_per_night"] = float(d.get("price_per_night", 0))
    d["capacity"] = int(d.get("capacity", 1))
    d["size_sqft"] = int(d.get("size_sqft", 0))
    return d


def _row_to_booking(row) -> dict | None:
    """Normalize SQL booking row numeric fields to standard types."""
    if row is None:
        return None
    d = dict(row)
    d["nights"] = int(d.get("nights", 1))
    d["guests_count"] = int(d.get("guests_count", 1))
    d["nightly_rate"] = float(d.get("nightly_rate", 0))
    d["subtotal"] = float(d.get("subtotal", 0))
    d["tax_amount"] = float(d.get("tax_amount", 0))
    d["total_price"] = float(d.get("total_price", 0))
    return d


def _ensure_sql_schema(backend: str, conn) -> list[str]:
    """Create users, rooms, bookings, and password_resets tables if missing."""
    bool_type = "BOOLEAN" if backend == "postgresql" else "INTEGER"
    active_default = "TRUE" if backend == "postgresql" else "1"
    amenities_type = "JSONB" if backend == "postgresql" else "TEXT"

    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS users (
            user_id VARCHAR(64) PRIMARY KEY,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(160) UNIQUE NOT NULL,
            phone VARCHAR(40) NOT NULL,
            password_hash TEXT NOT NULL,
            role VARCHAR(20) NOT NULL,
            is_active {bool_type} NOT NULL DEFAULT {active_default},
            created_at VARCHAR(64) NOT NULL,
            updated_at VARCHAR(64)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_users_email ON users (email)",
        f"""
        CREATE TABLE IF NOT EXISTS rooms (
            room_id VARCHAR(64) PRIMARY KEY,
            room_number VARCHAR(20) UNIQUE NOT NULL,
            name VARCHAR(120) NOT NULL,
            category VARCHAR(60) NOT NULL,
            price_per_night DOUBLE PRECISION NOT NULL,
            capacity INTEGER NOT NULL,
            bed_type VARCHAR(80) NOT NULL,
            size_sqft INTEGER NOT NULL,
            status VARCHAR(30) NOT NULL DEFAULT 'Available',
            image_url TEXT NOT NULL,
            amenities {amenities_type} NOT NULL,
            description TEXT NOT NULL,
            created_at VARCHAR(64) NOT NULL,
            updated_at VARCHAR(64)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_rooms_number ON rooms (room_number)",
        """
        CREATE TABLE IF NOT EXISTS bookings (
            booking_id VARCHAR(64) PRIMARY KEY,
            user_id VARCHAR(64) NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            guest_name VARCHAR(120) NOT NULL,
            guest_email VARCHAR(160) NOT NULL,
            room_id VARCHAR(64) NOT NULL REFERENCES rooms(room_id) ON DELETE RESTRICT,
            room_number VARCHAR(20) NOT NULL,
            room_name VARCHAR(120) NOT NULL,
            room_category VARCHAR(60) NOT NULL,
            check_in VARCHAR(20) NOT NULL,
            check_out VARCHAR(20) NOT NULL,
            nights INTEGER NOT NULL,
            guests_count INTEGER NOT NULL,
            nightly_rate DOUBLE PRECISION NOT NULL,
            subtotal DOUBLE PRECISION NOT NULL,
            tax_amount DOUBLE PRECISION NOT NULL,
            total_price DOUBLE PRECISION NOT NULL,
            special_requests TEXT DEFAULT '',
            status VARCHAR(30) NOT NULL DEFAULT 'Confirmed',
            created_at VARCHAR(64) NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_bookings_user_id ON bookings (user_id)",
        "CREATE INDEX IF NOT EXISTS idx_bookings_room_id ON bookings (room_id)",
        """
        CREATE TABLE IF NOT EXISTS password_resets (
            token_hash VARCHAR(128) PRIMARY KEY,
            user_id VARCHAR(64) NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            expires_at VARCHAR(64) NOT NULL,
            used_at VARCHAR(64),
            created_at VARCHAR(64) NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_password_resets_user_id ON password_resets (user_id)",
    ]

    cur = conn.cursor()
    for stmt in statements:
        cur.execute(stmt)
    return ["users", "rooms", "bookings", "password_resets"]


def ensure_tables_exist() -> list[str]:
    """Ensure tables exist on whichever database backend is active."""
    backend = get_active_backend()
    if backend == "dynamodb":
        return dynamodb.ensure_tables_exist()
    with _sql_connection() as (sql_backend, conn):
        return _ensure_sql_schema(sql_backend, conn)


def ensure_initialized(auto_seed: bool = True) -> None:
    """Thread-safe one-time schema initialization (and optional empty-DB seeding)."""
    backend = get_active_backend()
    if backend == "dynamodb":
        return
    target_key = _get_target_key()
    with _schema_lock:
        if target_key in _initialized_targets:
            return
        with _sql_connection() as (sql_backend, conn):
            _ensure_sql_schema(sql_backend, conn)
            if auto_seed:
                _seed_sql_if_empty(sql_backend, conn)
        _initialized_targets.add(target_key)


def _seed_sql_if_empty(backend: str, conn) -> None:
    """Seed initial accounts, luxury suites, and sample bookings only when tables are empty."""
    from database.seed_data import build_sample_bookings, build_sample_rooms, build_sample_users

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) AS cnt FROM users")
    row = cur.fetchone()
    user_count = row["cnt"] if isinstance(row, dict) else row[0]

    cur.execute("SELECT COUNT(*) AS cnt FROM rooms")
    row = cur.fetchone()
    room_count = row["cnt"] if isinstance(row, dict) else row[0]

    p = _ph(backend)
    if user_count == 0:
        for u in build_sample_users():
            cur.execute(
                f"""
                INSERT INTO users (user_id, full_name, email, phone, password_hash, role, is_active, created_at)
                VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
                ON CONFLICT (email) DO NOTHING
                """,
                (
                    u["user_id"],
                    u["full_name"],
                    u["email"],
                    u["phone"],
                    u["password_hash"],
                    u["role"],
                    bool(u["is_active"]) if backend == "postgresql" else int(bool(u["is_active"])),
                    u["created_at"],
                ),
            )

    if room_count == 0:
        for r in build_sample_rooms():
            cur.execute(
                f"""
                INSERT INTO rooms (
                    room_id, room_number, name, category, price_per_night, capacity,
                    bed_type, size_sqft, status, image_url, amenities, description, created_at
                )
                VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
                ON CONFLICT (room_id) DO NOTHING
                """,
                (
                    r["room_id"],
                    r["room_number"],
                    r["name"],
                    r["category"],
                    float(r["price_per_night"]),
                    int(r["capacity"]),
                    r["bed_type"],
                    int(r["size_sqft"]),
                    r["status"],
                    r["image_url"],
                    json.dumps(r["amenities"]),
                    r["description"],
                    r["created_at"],
                ),
            )

    cur.execute("SELECT COUNT(*) AS cnt FROM bookings")
    row = cur.fetchone()
    booking_count = row["cnt"] if isinstance(row, dict) else row[0]
    if booking_count == 0 and user_count == 0 and room_count == 0:
        for b in build_sample_bookings():
            cur.execute(
                f"""
                INSERT INTO bookings (
                    booking_id, user_id, guest_name, guest_email, room_id, room_number,
                    room_name, room_category, check_in, check_out, nights, guests_count,
                    nightly_rate, subtotal, tax_amount, total_price, special_requests, status, created_at
                )
                VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
                ON CONFLICT (booking_id) DO NOTHING
                """,
                (
                    b["booking_id"],
                    b["user_id"],
                    b["guest_name"],
                    b["guest_email"],
                    b["room_id"],
                    b["room_number"],
                    b["room_name"],
                    b["room_category"],
                    b["check_in"],
                    b["check_out"],
                    int(b["nights"]),
                    int(b["guests_count"]),
                    float(b["nightly_rate"]),
                    float(b["subtotal"]),
                    float(b["tax_amount"]),
                    float(b["total_price"]),
                    b.get("special_requests", ""),
                    b["status"],
                    b["created_at"],
                ),
            )


def get_friendly_database_error(exc: Exception) -> str:
    """Return an actionable database error message without exposing passwords or AWS secrets."""
    backend = get_active_backend()
    if backend == "dynamodb":
        return dynamodb.get_friendly_dynamodb_error(exc)
    if backend == "postgresql":
        msg = str(exc)
        if "password" in msg.lower() or "authentication failed" in msg.lower():
            return "PostgreSQL authentication failed. Verify DATABASE_URL credentials in environment variables."
        if "could not translate host name" in msg.lower() or "timeout" in msg.lower() or "connection refused" in msg.lower():
            return "Cannot reach PostgreSQL database host. Verify DATABASE_URL and network/SSL settings."
        return f"PostgreSQL database error: {type(exc).__name__}"
    return f"SQLite database error: {exc}"


def verify_database_connection(auto_create_tables: bool = False) -> tuple[bool, str]:
    """Verify active database connectivity honestly (PostgreSQL, SQLite, or optional DynamoDB)."""
    cfg = reload_runtime_settings()
    backend = cfg["db_backend"]
    if backend == "dynamodb":
        return dynamodb.verify_dynamodb_connection(auto_create_tables=auto_create_tables)
    try:
        if auto_create_tables:
            ensure_initialized(auto_seed=False)
        with _sql_connection() as (sql_backend, conn):
            _ensure_sql_schema(sql_backend, conn)
            _seed_sql_if_empty(sql_backend, conn)
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
        if sql_backend == "postgresql":
            return True, "PostgreSQL Cloud Database Connected Successfully"
        on_render = bool(os.getenv("RENDER") or os.getenv("RENDER_EXTERNAL_URL"))
        if on_render:
            return (
                True,
                "SQLite Fallback Active (ephemeral storage on Render — set DATABASE_URL for persistent Neon PostgreSQL Free)",
            )
        return True, "SQLite Database Connected Successfully (Local Fallback)"
    except Exception as exc:
        logger.warning("Database verification failed (%s): %s", backend, exc)
        return False, get_friendly_database_error(exc)


def check_database_health() -> dict:
    """Return structured non-secret health metadata for /health."""
    cfg = reload_runtime_settings()
    backend = cfg["db_backend"]
    if backend == "dynamodb":
        health = dynamodb.check_dynamodb_health()
        health["backend"] = "dynamodb"
        return health
    ok, msg = verify_database_connection(auto_create_tables=True)
    return {
        "backend": backend,
        "connected": ok,
        "message": msg,
        "tables": ["users", "rooms", "bookings", "password_resets"] if ok else [],
    }


# ============================================================
# Users Repository
# ============================================================

def get_user_by_email(email: str) -> dict | None:
    """Look up a user by normalized email."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_user_by_email(email)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM users WHERE email = {p}", (email.strip().lower(),))
        return _row_to_user(cur.fetchone())


def get_user_by_id(user_id: str) -> dict | None:
    """Fetch a single user by primary key user_id."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_user_by_id(user_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM users WHERE user_id = {p}", (user_id,))
        return _row_to_user(cur.fetchone())


def create_user(user_doc: dict) -> dict:
    """Insert a new user record."""
    if get_active_backend() == "dynamodb":
        return dynamodb.create_user(user_doc)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        is_active_val = bool(user_doc.get("is_active", True)) if backend == "postgresql" else int(bool(user_doc.get("is_active", True)))
        cur = conn.cursor()
        cur.execute(
            f"""
            INSERT INTO users (user_id, full_name, email, phone, password_hash, role, is_active, created_at)
            VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
            """,
            (
                user_doc["user_id"],
                user_doc["full_name"],
                user_doc["email"].strip().lower(),
                user_doc["phone"],
                user_doc["password_hash"],
                user_doc["role"],
                is_active_val,
                user_doc["created_at"],
            ),
        )
    return user_doc


def list_users() -> list[dict]:
    """Return all user accounts."""
    if get_active_backend() == "dynamodb":
        return dynamodb.list_users()
    ensure_initialized()
    with _sql_connection() as (_backend, conn):
        cur = conn.cursor()
        cur.execute("SELECT * FROM users")
        return [_row_to_user(r) for r in cur.fetchall()]


def update_user_status(user_id: str, is_active: bool) -> bool:
    """Activate or deactivate a user account."""
    if get_active_backend() == "dynamodb":
        return dynamodb.update_user_status(user_id, is_active)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        val = bool(is_active) if backend == "postgresql" else int(bool(is_active))
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET is_active = {p} WHERE user_id = {p}", (val, user_id))
    return True


def update_user_profile(user_id: str, updates: dict) -> dict | None:
    """Update allowed user profile attributes safely."""
    if get_active_backend() == "dynamodb":
        return dynamodb.update_user_profile(user_id, updates)
    if not updates:
        return get_user_by_id(user_id)
    ensure_initialized()
    filtered = {k: v for k, v in updates.items() if k in _USER_UPDATABLE_COLUMNS}
    if not filtered:
        return get_user_by_id(user_id)
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        assignments = ", ".join(f"{col} = {p}" for col in filtered.keys())
        values = []
        for col, val in filtered.items():
            if col == "is_active" and backend == "sqlite":
                values.append(int(bool(val)))
            else:
                values.append(val)
        values.append(user_id)
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {assignments} WHERE user_id = {p}", tuple(values))
        if cur.rowcount == 0:
            return None
        cur.execute(f"SELECT * FROM users WHERE user_id = {p}", (user_id,))
        return _row_to_user(cur.fetchone())


def delete_user_by_id(user_id: str) -> bool:
    """Delete a user record by user_id."""
    if get_active_backend() == "dynamodb":
        return dynamodb.delete_user_by_id(user_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"DELETE FROM users WHERE user_id = {p}", (user_id,))
    return True


# ============================================================
# Password Reset Tokens Repository
# ============================================================

def create_password_reset_token(
    token_hash: str, user_id: str, expires_at: str, created_at: str
) -> None:
    """Persist a single-use SHA-256 password reset token hash."""
    if get_active_backend() == "dynamodb":
        dynamodb.update_user_profile(
            user_id,
            {
                "reset_token_hash": token_hash,
                "reset_expires_at": expires_at,
            },
        )
        return
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"DELETE FROM password_resets WHERE user_id = {p} AND used_at IS NULL",
            (user_id,),
        )
        cur.execute(
            f"""
            INSERT INTO password_resets (token_hash, user_id, expires_at, used_at, created_at)
            VALUES ({p}, {p}, {p}, NULL, {p})
            """,
            (token_hash, user_id, expires_at, created_at),
        )


def get_password_reset_token(token_hash: str) -> dict | None:
    """Fetch a stored password reset record by SHA-256 token hash."""
    if get_active_backend() == "dynamodb":
        for u in dynamodb.list_users():
            if u.get("reset_token_hash") == token_hash:
                return {
                    "token_hash": token_hash,
                    "user_id": u["user_id"],
                    "expires_at": u.get("reset_expires_at", ""),
                    "used_at": None,
                }
        return None
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM password_resets WHERE token_hash = {p}",
            (token_hash,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def mark_password_reset_used(token_hash: str, used_at: str, user_id: str | None = None) -> None:
    """Invalidate a reset token after password update."""
    if get_active_backend() == "dynamodb":
        if user_id:
            dynamodb.update_user_profile(
                user_id,
                {"reset_token_hash": "", "reset_expires_at": ""},
            )
        return
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"UPDATE password_resets SET used_at = {p} WHERE token_hash = {p}",
            (used_at, token_hash),
        )


# ============================================================
# Rooms Repository
# ============================================================

def list_rooms() -> list[dict]:
    """Return all rooms in the hotel."""
    if get_active_backend() == "dynamodb":
        return dynamodb.list_rooms()
    ensure_initialized()
    with _sql_connection() as (_backend, conn):
        cur = conn.cursor()
        cur.execute("SELECT * FROM rooms")
        return [_row_to_room(r) for r in cur.fetchall()]


def get_room_by_id(room_id: str) -> dict | None:
    """Fetch a room by primary key room_id."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_room_by_id(room_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM rooms WHERE room_id = {p}", (room_id,))
        return _row_to_room(cur.fetchone())


def get_room_by_number(room_number: str) -> dict | None:
    """Look up a room by room_number."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_room_by_number(room_number)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM rooms WHERE room_number = {p}",
            (str(room_number).strip(),),
        )
        return _row_to_room(cur.fetchone())


def create_room(room_doc: dict) -> dict:
    """Insert a new room record."""
    if get_active_backend() == "dynamodb":
        return dynamodb.create_room(room_doc)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"""
            INSERT INTO rooms (
                room_id, room_number, name, category, price_per_night, capacity,
                bed_type, size_sqft, status, image_url, amenities, description, created_at
            )
            VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
            """,
            (
                room_doc["room_id"],
                room_doc["room_number"],
                room_doc["name"],
                room_doc["category"],
                float(room_doc["price_per_night"]),
                int(room_doc["capacity"]),
                room_doc["bed_type"],
                int(room_doc["size_sqft"]),
                room_doc.get("status", "Available"),
                room_doc["image_url"],
                json.dumps(room_doc.get("amenities", [])),
                room_doc["description"],
                room_doc["created_at"],
            ),
        )
    return room_doc


def update_room(room_id: str, updates: dict) -> dict | None:
    """Apply partial field updates to a room item safely."""
    if get_active_backend() == "dynamodb":
        return dynamodb.update_room(room_id, updates)
    if not updates:
        return get_room_by_id(room_id)
    ensure_initialized()
    filtered = {k: v for k, v in updates.items() if k in _ROOM_UPDATABLE_COLUMNS}
    if not filtered:
        return get_room_by_id(room_id)
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        assignments = ", ".join(f"{col} = {p}" for col in filtered.keys())
        values = []
        for col, val in filtered.items():
            if col == "amenities":
                values.append(json.dumps(val))
            elif col == "price_per_night":
                values.append(float(val))
            elif col in ("capacity", "size_sqft"):
                values.append(int(val))
            else:
                values.append(val)
        values.append(room_id)
        cur = conn.cursor()
        cur.execute(f"UPDATE rooms SET {assignments} WHERE room_id = {p}", tuple(values))
        if cur.rowcount == 0:
            return None
        cur.execute(f"SELECT * FROM rooms WHERE room_id = {p}", (room_id,))
        return _row_to_room(cur.fetchone())


def delete_room_by_id(room_id: str) -> bool:
    """Delete a room record."""
    if get_active_backend() == "dynamodb":
        return dynamodb.delete_room_by_id(room_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"DELETE FROM rooms WHERE room_id = {p}", (room_id,))
    return True


# ============================================================
# Bookings Repository
# ============================================================

def list_bookings() -> list[dict]:
    """Return all bookings across the hotel."""
    if get_active_backend() == "dynamodb":
        return dynamodb.list_bookings()
    ensure_initialized()
    with _sql_connection() as (_backend, conn):
        cur = conn.cursor()
        cur.execute("SELECT * FROM bookings")
        return [_row_to_booking(r) for r in cur.fetchall()]


def list_bookings_by_user(user_id: str) -> list[dict]:
    """Return all bookings belonging to a specific guest."""
    if get_active_backend() == "dynamodb":
        return dynamodb.list_bookings_by_user(user_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM bookings WHERE user_id = {p}", (user_id,))
        return [_row_to_booking(r) for r in cur.fetchall()]


def list_bookings_by_room(room_id: str) -> list[dict]:
    """Return all bookings for a specific room."""
    if get_active_backend() == "dynamodb":
        return dynamodb.list_bookings_by_room(room_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM bookings WHERE room_id = {p}", (room_id,))
        return [_row_to_booking(r) for r in cur.fetchall()]


def get_booking_by_id(booking_id: str) -> dict | None:
    """Fetch a single booking by primary key booking_id."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_booking_by_id(booking_id)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM bookings WHERE booking_id = {p}", (booking_id,))
        return _row_to_booking(cur.fetchone())


def create_booking(booking_doc: dict) -> dict:
    """Insert a new booking record."""
    if get_active_backend() == "dynamodb":
        return dynamodb.create_booking(booking_doc)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"""
            INSERT INTO bookings (
                booking_id, user_id, guest_name, guest_email, room_id, room_number,
                room_name, room_category, check_in, check_out, nights, guests_count,
                nightly_rate, subtotal, tax_amount, total_price, special_requests, status, created_at
            )
            VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})
            """,
            (
                booking_doc["booking_id"],
                booking_doc["user_id"],
                booking_doc["guest_name"],
                booking_doc["guest_email"],
                booking_doc["room_id"],
                booking_doc["room_number"],
                booking_doc["room_name"],
                booking_doc["room_category"],
                booking_doc["check_in"],
                booking_doc["check_out"],
                int(booking_doc["nights"]),
                int(booking_doc["guests_count"]),
                float(booking_doc["nightly_rate"]),
                float(booking_doc["subtotal"]),
                float(booking_doc["tax_amount"]),
                float(booking_doc["total_price"]),
                booking_doc.get("special_requests", ""),
                booking_doc.get("status", "Confirmed"),
                booking_doc["created_at"],
            ),
        )
    return booking_doc


def update_booking_status(booking_id: str, status: str) -> dict | None:
    """Update a reservation's status."""
    if get_active_backend() == "dynamodb":
        return dynamodb.update_booking_status(booking_id, status)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"UPDATE bookings SET status = {p} WHERE booking_id = {p}",
            (status, booking_id),
        )
        if cur.rowcount == 0:
            return None
        cur.execute(f"SELECT * FROM bookings WHERE booking_id = {p}", (booking_id,))
        return _row_to_booking(cur.fetchone())
