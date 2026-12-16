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
    """Normalize postgres:// URLs into postgresql:// for psycopg."""
    cleaned = (raw_url or "").strip()
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


def reload_runtime_settings() -> dict:
    """Reload runtime database, SMTP email, and optional AWS settings."""
    env_file_vals = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=False)

    raw_db_backend = (
        os.getenv("DB_BACKEND")
        or env_file_vals.get("DB_BACKEND")
        or "auto"
    ).strip().lower()

    database_url = _normalize_database_url(
        os.getenv("DATABASE_URL") or env_file_vals.get("DATABASE_URL", "")
    )
    sqlite_db_path = (
        os.getenv("SQLITE_DB_PATH")
        or env_file_vals.get("SQLITE_DB_PATH")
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
        os.getenv("AWS_DEFAULT_REGION")
        or os.getenv("AWS_REGION")
        or env_file_vals.get("AWS_DEFAULT_REGION")
        or env_file_vals.get("AWS_REGION")
        or "us-east-1"
    ).strip()
    table_prefix = (
        os.getenv("DYNAMODB_TABLE_NAME")
        or env_file_vals.get("DYNAMODB_TABLE_NAME")
        or "BlissfulAbodes"
    ).strip() or "BlissfulAbodes"

    users_table = (env_file_vals.get("DYNAMODB_USERS_TABLE") or os.getenv("DYNAMODB_USERS_TABLE") or "").strip() or f"{table_prefix}_Users"
    rooms_table = (env_file_vals.get("DYNAMODB_ROOMS_TABLE") or os.getenv("DYNAMODB_ROOMS_TABLE") or "").strip() or f"{table_prefix}_Rooms"
    bookings_table = (env_file_vals.get("DYNAMODB_BOOKINGS_TABLE") or os.getenv("DYNAMODB_BOOKINGS_TABLE") or "").strip() or f"{table_prefix}_Bookings"

    smtp_host = (os.getenv("SMTP_HOST") or env_file_vals.get("SMTP_HOST", "")).strip()
    smtp_port_raw = (os.getenv("SMTP_PORT") or env_file_vals.get("SMTP_PORT") or "587").strip()
    try:
        smtp_port = int(smtp_port_raw)
    except ValueError:
        smtp_port = 587
    smtp_username = (os.getenv("SMTP_USERNAME") or env_file_vals.get("SMTP_USERNAME", "")).strip()
    smtp_password = os.getenv("SMTP_PASSWORD") or env_file_vals.get("SMTP_PASSWORD", "") or ""
    smtp_from_email = (
        os.getenv("SMTP_FROM_EMAIL")
        or env_file_vals.get("SMTP_FROM_EMAIL")
        or smtp_username
        or os.getenv("ADMIN_EMAIL")
        or env_file_vals.get("ADMIN_EMAIL")
        or "admin@blissfulabodes.com"
    ).strip()
    smtp_use_tls = (os.getenv("SMTP_USE_TLS") or env_file_vals.get("SMTP_USE_TLS", "True")).lower() == "true"
    smtp_use_ssl = (os.getenv("SMTP_USE_SSL") or env_file_vals.get("SMTP_USE_SSL", "False")).lower() == "true"

    admin_email = (
        os.getenv("ADMIN_EMAIL")
        or env_file_vals.get("ADMIN_EMAIL", "admin@blissfulabodes.com")
    ).strip().lower()

    reset_exp_raw = (
        os.getenv("PASSWORD_RESET_EXPIRY_MINUTES")
        or env_file_vals.get("PASSWORD_RESET_EXPIRY_MINUTES")
        or "30"
    ).strip()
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
        "aws_access_key_id": (os.getenv("AWS_ACCESS_KEY_ID") or env_file_vals.get("AWS_ACCESS_KEY_ID", "")).strip(),
        "aws_secret_access_key": (os.getenv("AWS_SECRET_ACCESS_KEY") or env_file_vals.get("AWS_SECRET_ACCESS_KEY", "")).strip(),
        "users_table": users_table,
        "rooms_table": rooms_table,
        "bookings_table": bookings_table,
        "use_local_dynamodb": (os.getenv("USE_LOCAL_DYNAMODB") or env_file_vals.get("USE_LOCAL_DYNAMODB", "False")).lower() == "true",
        "dynamodb_endpoint_url": (os.getenv("DYNAMODB_ENDPOINT_URL") or env_file_vals.get("DYNAMODB_ENDPOINT_URL", "http://localhost:8000")).strip(),
        "sns_topic_arn": (
            os.getenv("AWS_SNS_TOPIC_ARN")
            or os.getenv("SNS_TOPIC_ARN")
            or env_file_vals.get("AWS_SNS_TOPIC_ARN")
            or env_file_vals.get("SNS_TOPIC_ARN", "")
        ).strip(),
        "sns_enabled": (os.getenv("SNS_ENABLED") or env_file_vals.get("SNS_ENABLED", "False")).lower() == "true",
        "sns_sms_enabled": (os.getenv("SNS_SMS_ENABLED") or env_file_vals.get("SNS_SMS_ENABLED", "False")).lower() == "true",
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
