"""Unified database repository supporting PostgreSQL (Neon Free), SQLite, and optional AWS DynamoDB."""

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import queue
import re
import sqlite3
import threading
from config import reload_runtime_settings
from database import dynamodb, migrations

logger = logging.getLogger(__name__)
_schema_lock = threading.Lock()
_pool_lock = threading.Lock()
_initialized_targets: set[tuple[str, str]] = set()
_pg_pools: dict[str, queue.LifoQueue] = {}
_PG_POOL_MAX_SIZE = 4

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

_DSN_SECRET_RE = re.compile(r"postgres(?:ql)?://[^\s'\"]+", re.IGNORECASE)
_PWD_SECRET_RE = re.compile(r"(password\s*=\s*)([^\s&;'\"]+)", re.IGNORECASE)


def _sanitize_db_error_text(raw: str) -> str:
    """Redact connection strings and password tokens before logging or returning errors."""
    cleaned = _DSN_SECRET_RE.sub("postgresql://[REDACTED]", raw or "")
    cleaned = _PWD_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def _iso_val(val) -> str:
    """Convert date/datetime/string database values cleanly into ISO strings."""
    if val is None:
        return ""
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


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


def close_pools() -> None:
    """Close any pooled PostgreSQL connections cleanly (useful in tests/shutdown)."""
    with _pool_lock:
        for q in _pg_pools.values():
            while True:
                try:
                    conn = q.get_nowait()
                    try:
                        conn.close()
                    except Exception:
                        pass
                except queue.Empty:
                    break
        _pg_pools.clear()


def _borrow_pg_connection(database_url: str):
    """Borrow a live pooled psycopg connection or open a fresh SSL connection."""
    import psycopg
    from psycopg.rows import dict_row

    with _pool_lock:
        pool = _pg_pools.get(database_url)
        if pool is None:
            pool = queue.LifoQueue(maxsize=_PG_POOL_MAX_SIZE)
            _pg_pools[database_url] = pool

    while True:
        try:
            conn = pool.get_nowait()
        except queue.Empty:
            break
        try:
            if not conn.closed:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                conn.commit()
                return conn
        except Exception:
            try:
                conn.close()
            except Exception:
                pass

    return psycopg.connect(
        database_url,
        connect_timeout=15,
        row_factory=dict_row,
    )


def _return_pg_connection(database_url: str, conn, broken: bool) -> None:
    """Return a healthy psycopg connection back to the pool or close if broken."""
    if broken or conn.closed:
        try:
            conn.close()
        except Exception:
            pass
        return

    with _pool_lock:
        pool = _pg_pools.get(database_url)
    if pool is None:
        try:
            conn.close()
        except Exception:
            pass
        return

    try:
        pool.put_nowait(conn)
    except queue.Full:
        try:
            conn.close()
        except Exception:
            pass


@contextmanager
def _sql_connection():
    """Open a PostgreSQL (pooled psycopg) or SQLite connection cleanly."""
    cfg = reload_runtime_settings()
    backend = cfg["db_backend"]

    if backend == "postgresql":
        dsn = cfg["database_url"]
        if not dsn:
            raise RuntimeError(
                "DATABASE_URL is not configured. Set DATABASE_URL (e.g., Neon PostgreSQL Free) "
                "or remove DB_BACKEND=postgresql to use the SQLite fallback."
            )
        conn = _borrow_pg_connection(dsn)
        broken = False
        try:
            yield backend, conn
            conn.commit()
        except Exception:
            broken = True
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            _return_pg_connection(dsn, conn, broken)
        return

    if cfg["database_url"]:
        raise RuntimeError(
            "Configuration conflict: DATABASE_URL is set, refusing to fall back silently to SQLite."
        )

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
    d["created_at"] = _iso_val(d.get("created_at"))
    if d.get("updated_at") is not None:
        d["updated_at"] = _iso_val(d.get("updated_at"))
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
    d["created_at"] = _iso_val(d.get("created_at"))
    if d.get("updated_at") is not None:
        d["updated_at"] = _iso_val(d.get("updated_at"))
    return d


def _row_to_booking(row) -> dict | None:
    """Normalize SQL booking row numeric and date fields to standard types."""
    if row is None:
        return None
    d = dict(row)
    d["check_in"] = _iso_val(d.get("check_in"))
    d["check_out"] = _iso_val(d.get("check_out"))
    d["created_at"] = _iso_val(d.get("created_at"))
    d["nights"] = int(d.get("nights", 1))
    d["guests_count"] = int(d.get("guests_count", 1))
    d["nightly_rate"] = float(d.get("nightly_rate", 0))
    d["subtotal"] = float(d.get("subtotal", 0))
    d["tax_amount"] = float(d.get("tax_amount", 0))
    d["total_price"] = float(d.get("total_price", 0))
    return d


def _ensure_sql_schema(backend: str, conn) -> list[str]:
    """Run idempotent schema migrations safely."""
    return migrations.run_sql_migrations(backend, conn)


def ensure_tables_exist() -> list[str]:
    """Ensure tables exist on whichever database backend is active."""
    backend = get_active_backend()
    if backend == "dynamodb":
        return dynamodb.ensure_tables_exist()
    with _sql_connection() as (sql_backend, conn):
        return _ensure_sql_schema(sql_backend, conn)


def ensure_initialized(auto_seed: bool = True) -> None:
    """Thread-safe one-time schema migration + optional empty-DB seeding."""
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
    """Log safe diagnostic details and return an actionable non-secret error message."""
    backend = get_active_backend()
    if backend == "dynamodb":
        return dynamodb.get_friendly_dynamodb_error(exc)

    err_type = type(exc).__name__
    sqlstate = getattr(exc, "sqlstate", None)
    safe_detail = _sanitize_db_error_text(str(exc))

    if backend == "postgresql":
        logger.error(
            "PostgreSQL error (%s, sqlstate=%s): %s",
            err_type,
            sqlstate,
            safe_detail.splitlines()[0] if safe_detail else "",
        )
        lower_msg = safe_detail.lower()
        if "password" in lower_msg or "authentication failed" in lower_msg:
            return "PostgreSQL authentication failed. Verify DATABASE_URL credentials in environment variables."
        if (
            "could not translate host name" in lower_msg
            or "failed to resolve host" in lower_msg
            or "timeout" in lower_msg
            or "connection refused" in lower_msg
            or err_type == "OperationalError"
        ):
            return "Cannot reach PostgreSQL database host. Verify DATABASE_URL and network/SSL settings."
        if err_type in ("UndefinedTable", "UndefinedColumn"):
            return f"PostgreSQL schema mismatch ({err_type}). Run database migrations (python -m database.migrations)."
        if err_type == "InsufficientPrivilege":
            return "PostgreSQL permission denied for the configured database role."
        if err_type == "UniqueViolation":
            return "A record with this unique value already exists in PostgreSQL."
        if sqlstate:
            return f"PostgreSQL database error ({err_type}, code {sqlstate}). Check server logs for details."
        return f"PostgreSQL database error ({err_type}). Check server logs for details."

    logger.error("SQLite error (%s): %s", err_type, safe_detail)
    return f"SQLite database error: {safe_detail}"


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
        logger.warning("Database verification failed (%s): %s", backend, _sanitize_db_error_text(str(exc)))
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
    """Look up a user by case-insensitive normalized email."""
    if get_active_backend() == "dynamodb":
        return dynamodb.get_user_by_email(email)
    ensure_initialized()
    with _sql_connection() as (backend, conn):
        p = _ph(backend)
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM users WHERE LOWER(email) = {p} LIMIT 1",
            (email.strip().lower(),),
        )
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
