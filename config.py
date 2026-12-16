"""Application configuration for Blissful Abodes Hotel Booking System."""

from datetime import timedelta
import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.exists():
    load_dotenv(ENV_FILE, override=False)


def _normalize_database_url(raw_url: str) -> str:
    """Normalize DATABASE_URL (strip accidental quotes/psql prefix, rewrite postgres://)."""
    cleaned = (raw_url or "").strip()
    if cleaned.lower().startswith("psql "):
        cleaned = cleaned[5:].strip()
    if (cleaned.startswith("'") and cleaned.endswith("'")) or (
        cleaned.startswith('"') and cleaned.endswith('"')
    ):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


def _resolve_env(env_file_vals: dict, key: str, default: str = "") -> str:
    """Resolve an env var giving explicit process os.environ keys precedence over .env."""
    if key in os.environ:
        return os.environ[key]
    if key in env_file_vals and env_file_vals[key] is not None:
        return str(env_file_vals[key])
    return default


def reload_runtime_settings() -> dict:
    """Reload runtime database, SMTP email, and optional AWS settings."""
    env_file_vals = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=False)

    raw_db_backend = (_resolve_env(env_file_vals, "DB_BACKEND", "auto") or "auto").strip().lower()
    database_url = _normalize_database_url(_resolve_env(env_file_vals, "DATABASE_URL", ""))
    sqlite_db_path = (
        _resolve_env(
            env_file_vals,
            "SQLITE_DB_PATH",
            str(BASE_DIR / "instance" / "blissful_abodes.db"),
        )
        or str(BASE_DIR / "instance" / "blissful_abodes.db")
    ).strip()

    if raw_db_backend in ("postgresql", "postgres"):
        active_db_backend = "postgresql"
    elif raw_db_backend == "sqlite":
        active_db_backend = "sqlite"
    elif raw_db_backend == "dynamodb":
        active_db_backend = "dynamodb"
    else:
        active_db_backend = "postgresql" if database_url else "sqlite"

    region = (
        _resolve_env(env_file_vals, "AWS_DEFAULT_REGION")
        or _resolve_env(env_file_vals, "AWS_REGION")
        or "us-east-1"
    ).strip()
    table_prefix = (
        _resolve_env(env_file_vals, "DYNAMODB_TABLE_NAME", "BlissfulAbodes") or "BlissfulAbodes"
    ).strip()

    users_table = _resolve_env(env_file_vals, "DYNAMODB_USERS_TABLE").strip() or f"{table_prefix}_Users"
    rooms_table = _resolve_env(env_file_vals, "DYNAMODB_ROOMS_TABLE").strip() or f"{table_prefix}_Rooms"
    bookings_table = _resolve_env(env_file_vals, "DYNAMODB_BOOKINGS_TABLE").strip() or f"{table_prefix}_Bookings"

    smtp_host = _resolve_env(env_file_vals, "SMTP_HOST").strip()
    smtp_port_raw = (_resolve_env(env_file_vals, "SMTP_PORT", "587") or "587").strip()
    try:
        smtp_port = int(smtp_port_raw)
    except ValueError:
        smtp_port = 587
    smtp_username = _resolve_env(env_file_vals, "SMTP_USERNAME").strip()
    smtp_password = _resolve_env(env_file_vals, "SMTP_PASSWORD")
    admin_email = (_resolve_env(env_file_vals, "ADMIN_EMAIL", "admin@blissfulabodes.com") or "admin@blissfulabodes.com").strip().lower()
    smtp_from_email = (
        _resolve_env(env_file_vals, "SMTP_FROM_EMAIL").strip()
        or smtp_username
        or admin_email
    ).strip()
    smtp_use_tls = _resolve_env(env_file_vals, "SMTP_USE_TLS", "True").lower() == "true"
    smtp_use_ssl = _resolve_env(env_file_vals, "SMTP_USE_SSL", "False").lower() == "true"

    reset_exp_raw = (_resolve_env(env_file_vals, "PASSWORD_RESET_EXPIRY_MINUTES", "30") or "30").strip()
    try:
        reset_expiry_minutes = max(5, int(reset_exp_raw))
    except ValueError:
        reset_expiry_minutes = 30

    settings = {
        "db_backend": active_db_backend,
        "db_backend_configured": raw_db_backend,
        "database_url": database_url,
        "sqlite_db_path": sqlite_db_path,
        "smtp_host": smtp_host,
        "smtp_port": smtp_port,
        "smtp_username": smtp_username,
        "smtp_password": smtp_password,
        "smtp_from_email": smtp_from_email,
        "smtp_use_tls": smtp_use_tls,
        "smtp_use_ssl": smtp_use_ssl,
        "password_reset_expiry_minutes": reset_expiry_minutes,
        "aws_default_region": region,
        "aws_access_key_id": _resolve_env(env_file_vals, "AWS_ACCESS_KEY_ID").strip(),
        "aws_secret_access_key": _resolve_env(env_file_vals, "AWS_SECRET_ACCESS_KEY").strip(),
        "users_table": users_table,
        "rooms_table": rooms_table,
        "bookings_table": bookings_table,
        "use_local_dynamodb": _resolve_env(env_file_vals, "USE_LOCAL_DYNAMODB", "False").lower() == "true",
        "dynamodb_endpoint_url": (_resolve_env(env_file_vals, "DYNAMODB_ENDPOINT_URL", "http://localhost:8000") or "http://localhost:8000").strip(),
        "sns_topic_arn": (
            _resolve_env(env_file_vals, "AWS_SNS_TOPIC_ARN")
            or _resolve_env(env_file_vals, "SNS_TOPIC_ARN")
        ).strip(),
        "sns_enabled": _resolve_env(env_file_vals, "SNS_ENABLED", "False").lower() == "true",
        "sns_sms_enabled": _resolve_env(env_file_vals, "SNS_SMS_ENABLED", "False").lower() == "true",
        "admin_email": admin_email,
    }

    # Keep Config class attributes synchronized with reloaded settings
    Config.DB_BACKEND = settings["db_backend"]
    Config.DATABASE_URL = settings["database_url"]
    Config.SQLITE_DB_PATH = settings["sqlite_db_path"]
    Config.SMTP_HOST = settings["smtp_host"]
    Config.SMTP_PORT = settings["smtp_port"]
    Config.SMTP_USERNAME = settings["smtp_username"]
    Config.SMTP_PASSWORD = settings["smtp_password"]
    Config.SMTP_FROM_EMAIL = settings["smtp_from_email"]
    Config.SMTP_USE_TLS = settings["smtp_use_tls"]
    Config.SMTP_USE_SSL = settings["smtp_use_ssl"]
    Config.PASSWORD_RESET_EXPIRY_MINUTES = settings["password_reset_expiry_minutes"]
    Config.AWS_DEFAULT_REGION = settings["aws_default_region"]
    Config.AWS_REGION = settings["aws_default_region"]
    Config.AWS_ACCESS_KEY_ID = settings["aws_access_key_id"]
    Config.AWS_SECRET_ACCESS_KEY = settings["aws_secret_access_key"]
    Config.DYNAMODB_TABLE_NAME = table_prefix
    Config.DYNAMODB_USERS_TABLE = settings["users_table"]
    Config.DYNAMODB_ROOMS_TABLE = settings["rooms_table"]
    Config.DYNAMODB_BOOKINGS_TABLE = settings["bookings_table"]
    Config.USE_LOCAL_DYNAMODB = settings["use_local_dynamodb"]
    Config.DYNAMODB_ENDPOINT_URL = settings["dynamodb_endpoint_url"]
    Config.SNS_TOPIC_ARN = settings["sns_topic_arn"]
    Config.AWS_SNS_TOPIC_ARN = settings["sns_topic_arn"]
    Config.SNS_ENABLED = settings["sns_enabled"]
    Config.SNS_SMS_ENABLED = settings["sns_sms_enabled"]
    Config.ADMIN_EMAIL = settings["admin_email"]
    return settings


def reload_aws_settings() -> dict:
    """Backward-compatible alias returning runtime and optional AWS settings."""
    return reload_runtime_settings()


class Config:
    """Base configuration shared across all environments."""

    APP_NAME = "Blissful Abodes"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-before-production")

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # Zero-Budget Primary Database Configuration (PostgreSQL/Neon -> SQLite fallback, AWS DynamoDB optional)
    DB_BACKEND = os.getenv("DB_BACKEND", "auto").strip().lower()
    DATABASE_URL = _normalize_database_url(os.getenv("DATABASE_URL", ""))
    SQLITE_DB_PATH = os.getenv(
        "SQLITE_DB_PATH", str(BASE_DIR / "instance" / "blissful_abodes.db")
    ).strip()

    # SMTP Email Notifications (replaces mandatory AWS SNS)
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587") or 587)
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL = (
        os.getenv("SMTP_FROM_EMAIL")
        or os.getenv("SMTP_USERNAME")
        or os.getenv("ADMIN_EMAIL", "admin@blissfulabodes.com")
    ).strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "True").lower() == "true"
    SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "False").lower() == "true"
    PASSWORD_RESET_EXPIRY_MINUTES = int(os.getenv("PASSWORD_RESET_EXPIRY_MINUTES", "30") or 30)

    # Optional AWS Region & Credentials (only used when DB_BACKEND=dynamodb or SNS_ENABLED=True)
    AWS_DEFAULT_REGION = (
        os.getenv("AWS_DEFAULT_REGION") or os.getenv("AWS_REGION") or "us-east-1"
    ).strip()
    AWS_REGION = AWS_DEFAULT_REGION
    AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()

    # Optional AWS DynamoDB Tables
    DYNAMODB_TABLE_NAME = os.getenv("DYNAMODB_TABLE_NAME", "BlissfulAbodes").strip() or "BlissfulAbodes"
    DYNAMODB_USERS_TABLE = (
        os.getenv("DYNAMODB_USERS_TABLE") or f"{DYNAMODB_TABLE_NAME}_Users"
    ).strip()
    DYNAMODB_ROOMS_TABLE = (
        os.getenv("DYNAMODB_ROOMS_TABLE") or f"{DYNAMODB_TABLE_NAME}_Rooms"
    ).strip()
    DYNAMODB_BOOKINGS_TABLE = (
        os.getenv("DYNAMODB_BOOKINGS_TABLE") or f"{DYNAMODB_TABLE_NAME}_Bookings"
    ).strip()

    # Optional Local DynamoDB Endpoint
    USE_LOCAL_DYNAMODB = os.getenv("USE_LOCAL_DYNAMODB", "False").lower() == "true"
    DYNAMODB_ENDPOINT_URL = os.getenv("DYNAMODB_ENDPOINT_URL", "http://localhost:8000")

    # Optional AWS SNS Notifications
    SNS_TOPIC_ARN = (os.getenv("AWS_SNS_TOPIC_ARN") or os.getenv("SNS_TOPIC_ARN", "")).strip()
    AWS_SNS_TOPIC_ARN = SNS_TOPIC_ARN
    SNS_ENABLED = os.getenv("SNS_ENABLED", "False").lower() == "true"
    SNS_SMS_ENABLED = os.getenv("SNS_SMS_ENABLED", "False").lower() == "true"
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@blissfulabodes.com").strip().lower()

    # Hotel Business Rules
    TAX_RATE = 0.12
    CURRENCY_SYMBOL = "₹"
    ROOM_CATEGORIES = (
        "Standard",
        "Deluxe",
        "Executive Suite",
        "Presidential Suite",
        "Garden Villa",
    )
    ROOM_STATUSES = ("Available", "Occupied", "Cleaning", "Maintenance")
    BOOKING_STATUSES = ("Confirmed", "Checked-In", "Checked-Out", "Cancelled")
    USER_ROLES = ("guest", "staff", "admin")

    # Default Seeded Admin Account (used only by initial seeding when database is empty)
    DEFAULT_ADMIN_EMAIL = (
        os.getenv("DEFAULT_ADMIN_EMAIL", "admin@blissfulabodes.com").strip().lower()
    )
    DEFAULT_ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@1234")


class DevelopmentConfig(Config):
    """Configuration for local development."""

    DEBUG = True


class ProductionConfig(Config):
    """Configuration for production deployment (Render Free / Gunicorn)."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.getenv("HTTPS_ENABLED", "False").lower() == "true"


config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
