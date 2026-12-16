"""Public home, informational, contact, and health-check routes for Blissful Abodes."""

import logging
import os
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from config import reload_runtime_settings
from database import dynamodb, repository as db
from services import email_service, room_service, sns_service
from services.security import is_valid_email

logger = logging.getLogger(__name__)
main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Render the luxury hotel homepage with featured rooms."""
    featured_rooms = []
    try:
        featured_rooms = room_service.get_featured_rooms(limit=6)
    except Exception as exc:
        logger.warning("Unable to load featured rooms: %s", exc)
        flash(db.get_friendly_database_error(exc), "warning")
    return render_template("index.html", featured_rooms=featured_rooms)


@main_bp.route("/about")
def about():
    """Render the About Blissful Abodes page."""
    return render_template("about.html")


@main_bp.route("/contact", methods=["GET", "POST"])
def contact():
    """Render and handle guest concierge contact inquiries."""
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip()
        subject = (request.form.get("subject") or "").strip()
        message = (request.form.get("message") or "").strip()

        if len(name) < 2 or len(name) > 80:
            flash("Please enter your full name (2–80 characters).", "danger")
            return render_template("contact.html")
        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("contact.html")
        if len(subject) < 3 or len(message) < 10:
            flash("Please provide a clear subject and message (at least 10 characters).", "danger")
            return render_template("contact.html")

        sent, email_msg = email_service.send_contact_inquiry_email(
            name=name, from_email=email, subject=subject, message=message
        )
        cfg = reload_runtime_settings()
        if cfg["sns_enabled"]:
            sns_service.publish_admin_alert(
                f"Concierge Inquiry: {subject}",
                f"From: {name} <{email}>\nSubject: {subject}\n\n{message}",
            )

        flash("Thank you for reaching out! Our 24/7 concierge team will reply shortly.", "success")
        if not sent and not email_service.is_smtp_configured():
            flash(
                "Note: Email notification was not dispatched because SMTP is not configured (set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM_EMAIL).",
                "info",
            )
        elif not sent:
            flash(f"Concierge note: {email_msg}", "warning")
        return redirect(url_for("main.contact"))

    return render_template("contact.html")


@main_bp.route("/favicon.ico")
def favicon():
    """Redirect legacy /favicon.ico requests to the SVG brand icon."""
    return redirect(url_for("static", filename="images/favicon.svg"))


@main_bp.route("/health")
def health():
    """Return application, active database, and email health status."""
    payload = {
        "status": "ok",
        "app": "Blissful Abodes",
        "environment": os.getenv("FLASK_ENV", "development"),
        "database": db.check_database_health(),
        "email": email_service.get_email_status(),
    }
    if request.args.get("check") == "aws":
        payload["dynamodb"] = dynamodb.check_dynamodb_health()
        payload["sns"] = sns_service.check_sns_health()
    return jsonify(payload), 200
