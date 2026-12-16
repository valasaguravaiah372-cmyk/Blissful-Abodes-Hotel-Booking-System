"""Idempotent schema migrations for Blissful Abodes (PostgreSQL & SQLite)."""

from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)

# Stable numeric key for PostgreSQL session/transaction advisory lock during DDL
_PG_MIGRATION_LOCK_ID = 78451290


def _column_exists(backend: str, cur, table_name: str, column_name: str) -> bool:
    """Check whether a column exists on table_name without modifying data."""
    if backend == "postgresql":
        cur.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = CURRENT_SCHEMA()
              AND table_name = %s
              AND column_name = %s
            LIMIT 1
            """,
            (table_name, column_name),
        )
        return cur.fetchone() is not None

    cur.execute(f"PRAGMA table_info({table_name})")
    rows = cur.fetchall()
    for row in rows:
        name = row["name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1]
        if name == column_name:
            return True
    return False


def _migration_001_initial_schema(backend: str, cur) -> None:
    """Create missing core tables and indexes without dropping existing data."""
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
    for stmt in statements:
        cur.execute(stmt)


def _migration_002_safe_columns_and_indexes(backend: str, cur) -> None:
    """Safely add any missing columns or case-insensitive email index on pre-existing schemas."""
    required_columns = [
        ("users", "phone", "VARCHAR(40) NOT NULL DEFAULT ''"),
        ("users", "is_active", "BOOLEAN NOT NULL DEFAULT TRUE" if backend == "postgresql" else "INTEGER NOT NULL DEFAULT 1"),
        ("users", "created_at", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("users", "updated_at", "VARCHAR(64)"),
        ("rooms", "updated_at", "VARCHAR(64)"),
        ("bookings", "special_requests", "TEXT DEFAULT ''"),
        ("password_resets", "used_at", "VARCHAR(64)"),
    ]
    for table_name, col_name, col_def in required_columns:
        if not _column_exists(backend, cur, table_name, col_name):
            if backend == "postgresql":
                cur.execute(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
            else:
                cur.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")

    if backend == "postgresql":
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email))")
    else:
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_email_lower ON users (email)")


MIGRATIONS = [
    ("001_initial_schema", "Create users, rooms, bookings, and password_resets tables", _migration_001_initial_schema),
    ("002_safe_columns_and_indexes", "Ensure optional columns and lowercase email index exist", _migration_002_safe_columns_and_indexes),
]


def run_sql_migrations(backend: str, conn) -> list[str]:
    """Run pending database migrations atomically with PostgreSQL advisory locking."""
    cur = conn.cursor()
    if backend == "postgresql":
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_PG_MIGRATION_LOCK_ID,))

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(64) PRIMARY KEY,
            description TEXT NOT NULL,
            applied_at VARCHAR(64) NOT NULL
        )
        """
    )

    # Always verify base tables exist in case an external schema reset occurred
    _migration_001_initial_schema(backend, cur)
    _migration_002_safe_columns_and_indexes(backend, cur)

    cur.execute("SELECT version FROM schema_migrations")
    rows = cur.fetchall()
    applied = {
        (row["version"] if isinstance(row, dict) or hasattr(row, "keys") else row[0])
        for row in rows
    }

    placeholder = "%s" if backend == "postgresql" else "?"
    newly_applied = []
    now_iso = datetime.now(timezone.utc).isoformat()
    for version, desc, _fn in MIGRATIONS:
        if version not in applied:
            cur.execute(
                f"INSERT INTO schema_migrations (version, description, applied_at) VALUES ({placeholder}, {placeholder}, {placeholder})",
                (version, desc, now_iso),
            )
            newly_applied.append(version)

    if newly_applied:
        logger.info("Applied %s SQL migrations: %s", backend, ", ".join(newly_applied))

    return ["users", "rooms", "bookings", "password_resets"]


if __name__ == "__main__":
    from database.repository import ensure_tables_exist, verify_database_connection

    tables = ensure_tables_exist()
    ok, msg = verify_database_connection(auto_create_tables=False)
    print(f"Tables verified: {', '.join(tables)} | {msg}")
    raise SystemExit(0 if ok else 1)
