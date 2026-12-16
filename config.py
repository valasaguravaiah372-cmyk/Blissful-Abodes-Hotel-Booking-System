"""Application configuration for Blissful Abodes Hotel Booking System."""

from datetime import timedelta
import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE, override=True)


def reload_aws_settings() -> dict:
    """Reload .env and return the latest AWS and DynamoDB settings."""
    env_file_vals = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=True)

    region = (
        env_file_vals.get("AWS_DEFAULT_REGION")
        or env_file_vals.get("AWS_REGION")
        or os.getenv("AWS_DEFAULT_REGION")
        or os.getenv("AWS_REGION")
        or "us-east-1"
    ).strip()
    table_prefix = (
        env_file_vals.get("DYNAMODB_TABLE_NAME")
        or os.getenv("DYNAMODB_TABLE_NAME")
        or "BlissfulAbodes"
    ).strip() or "BlissfulAbodes"

    users_table = (env_file_vals.get("DYNAMODB_USERS_TABLE") or "").strip() or f"{table_prefix}_Users"
    rooms_table = (env_file_vals.get("DYNAMODB_ROOMS_TABLE") or "").strip() or f"{table_prefix}_Rooms"
    bookings_table = (env_file_vals.get("DYNAMODB_BOOKINGS_TABLE") or "").strip() or f"{table_prefix}_Bookings"

    settings = {
        "aws_default_region": region,
        "aws_access_key_id": (env_file_vals.get("AWS_ACCESS_KEY_ID") or os.getenv("AWS_ACCESS_KEY_ID", "")).strip(),
        "aws_secret_access_key": (env_file_vals.get("AWS_SECRET_ACCESS_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY", "")).strip(),
        "users_table": users_table,
        "rooms_table": rooms_table,
        "bookings_table": bookings_table,
        "use_local_dynamodb": (env_file_vals.get("USE_LOCAL_DYNAMODB") or os.getenv("USE_LOCAL_DYNAMODB", "False")).lower() == "true",
        "dynamodb_endpoint_url": (env_file_vals.get("DYNAMODB_ENDPOINT_URL") or os.getenv("DYNAMODB_ENDPOINT_URL", "http://localhost:8000")).strip(),
        "sns_topic_arn": (
            env_file_vals.get("AWS_SNS_TOPIC_ARN")
            or env_file_vals.get("SNS_TOPIC_ARN")
            or os.getenv("AWS_SNS_TOPIC_ARN")
            or os.getenv("SNS_TOPIC_ARN", "")
        ).strip(),
        "sns_enabled": (env_file_vals.get("SNS_ENABLED") or os.getenv("SNS_ENABLED", "False")).lower() == "true",
        "sns_sms_enabled": (env_file_vals.get("SNS_SMS_ENABLED") or os.getenv("SNS_SMS_ENABLED", "False")).lower() == "true",
        "admin_email": (
            env_file_vals.get("ADMIN_EMAIL")
            or os.getenv("ADMIN_EMAIL", "admin@blissfulabodes.com")
        ).strip().lower(),
    }

    # Keep Config class attributes synchronized with reloaded .env values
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


class Config:
    """Base configuration shared across all environments."""

    APP_NAME = "Blissful Abodes"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-before-production")

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # AWS Region & Optional Local Credentials (IAM Role is preferred on EC2)
    AWS_DEFAULT_REGION = (
        os.getenv("AWS_DEFAULT_REGION") or os.getenv("AWS_REGION") or "us-east-1"
    ).strip()
    AWS_REGION = AWS_DEFAULT_REGION
    AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()

    # AWS DynamoDB Tables (supports DYNAMODB_TABLE_NAME prefix or explicit table names)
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

    # AWS SNS Notifications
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

    # Default Seeded Admin Account (used only by database/seed_data.py)
    DEFAULT_ADMIN_EMAIL = (
        os.getenv("DEFAULT_ADMIN_EMAIL", "admin@blissfulabodes.com").strip().lower()
    )
    DEFAULT_ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@1234")


class DevelopmentConfig(Config):
    """Configuration for local development."""

    DEBUG = True


class ProductionConfig(Config):
    """Configuration for AWS EC2 production deployment."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.getenv("HTTPS_ENABLED", "False").lower() == "true"


config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
