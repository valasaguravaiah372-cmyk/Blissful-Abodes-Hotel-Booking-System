"""Main Flask application entry point for Blissful Abodes."""

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from flask import Flask, abort, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix
from config import Config, config_by_name
from database import repository as db
from routes.admin_routes import admin_bp
from routes.auth_routes import auth_bp
from routes.guest_routes import guest_bp
from routes.main_routes import main_bp
from routes.staff_routes import staff_bp
from services.security import generate_csrf_token, get_current_user, validate_csrf_token


def _configure_logging(app: Flask) -> None:
    """Configure console and rotating file logging for local and EC2 production."""
    log_level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    if not any(isinstance(h, logging.StreamHandler) for h in root_logger.handlers):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root_logger.addHandler(stream_handler)

    try:
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(exist_ok=True)
        log_file = log_dir / "blissful_abodes.log"
        if not any(
            isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", "") == str(log_file)
            for h in root_logger.handlers
        ):
            file_handler = RotatingFileHandler(
                log_file, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            root_logger.addHandler(file_handler)
    except OSError:
        app.logger.warning("Could not initialize file logger; continuing with console logging.")


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Blissful Abodes Flask application."""
    env_name = config_name or os.getenv("FLASK_ENV", "development")
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    app.config.from_object(config_by_name.get(env_name, config_by_name["default"]))
    app.config.setdefault("WTF_CSRF_ENABLED", True)
    if env_name == "production":
        app.config["SESSION_COOKIE_SECURE"] = (
            os.getenv("HTTPS_ENABLED", "False").lower() == "true"
        )

    if not app.config.get("DEBUG") and not app.config.get("TESTING"):
        secret = (app.config.get("SECRET_KEY") or "").strip()
        if secret in ("", "dev-only-change-before-production", "replace-with-a-long-random-secret-key") or len(secret) < 24:
            raise RuntimeError(
                "Refusing to start in production without a strong SECRET_KEY in .env."
            )

    _configure_logging(app)

    # Ensure primary database migrations and empty-DB defaults exist without exposing secrets
    try:
        if not app.config.get("TESTING"):
            active_backend = db.get_active_backend()
            if env_name == "production" and active_backend == "sqlite":
                app.logger.warning(
                    "DATABASE_URL is not configured in production; temporary SQLite fallback is active."
                )
            db.ensure_initialized(auto_seed=True)
    except Exception as exc:
        app.logger.error("Database initialization deferred (%s)", type(exc).__name__)

    # Register Blueprints
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(guest_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(admin_bp)

    @app.before_request
    def enforce_csrf():
        """Validate CSRF token on all state-changing requests."""
        if not app.config.get("WTF_CSRF_ENABLED", True):
            return None
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            submitted = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
            if not validate_csrf_token(submitted):
                app.logger.warning("CSRF validation failed for %s %s", request.method, request.path)
                abort(403)
        return None

    @app.after_request
    def apply_security_headers(response):
        """Attach defense-in-depth HTTP security headers to all responses."""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.context_processor
    def inject_globals():
        """Make user session, CSRF helper, and hotel constants available to templates."""
        return {
            "current_user": get_current_user(),
            "csrf_token": generate_csrf_token,
            "app_name": Config.APP_NAME,
            "currency": Config.CURRENCY_SYMBOL,
            "tax_rate": Config.TAX_RATE,
            "room_categories": Config.ROOM_CATEGORIES,
            "room_statuses": Config.ROOM_STATUSES,
            "booking_statuses": Config.BOOKING_STATUSES,
        }

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "error.html",
                code=403,
                title="Access Restricted",
                message="You do not have permission to perform this action or your session expired.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The suite or page you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(_error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Unexpected Server Error",
                message="Something went wrong on our server. Please check logs and try again.",
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    env_path = Path(__file__).resolve().parent / ".env"
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=app.config.get("DEBUG", True),
        extra_files=[str(env_path)] if env_path.exists() else None,
    )
