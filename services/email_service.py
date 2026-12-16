"""SMTP email notification service for Blissful Abodes (zero-AWS required)."""

from email.message import EmailMessage
import logging
import smtplib
import ssl
import threading
from config import Config, reload_runtime_settings

logger = logging.getLogger(__name__)

_email_lock = threading.Lock()
_dispatched_emails: set[tuple[str, str, str]] = set()
_MAX_TRACKED_EMAILS = 5000


def _mark_dispatched_once(event_key: tuple[str, str, str]) -> bool:
    """Return True if this recipient/event email has not been sent yet."""
    with _email_lock:
        if event_key in _dispatched_emails:
            return False
        if len(_dispatched_emails) >= _MAX_TRACKED_EMAILS:
            _dispatched_emails.clear()
        _dispatched_emails.add(event_key)
        return True


def _unmark_dispatched(event_key: tuple[str, str, str]) -> None:
    """Release deduplication lock if sending failed."""
    with _email_lock:
        _dispatched_emails.discard(event_key)


def is_smtp_configured() -> bool:
    """Return True when SMTP host, port, and sender/auth settings are configured."""
    cfg = reload_runtime_settings()
    if not cfg["smtp_host"] or not cfg["smtp_from_email"]:
        return False
    if cfg["smtp_username"] and not cfg["smtp_password"]:
        return False
    return True


def get_email_status() -> dict:
    """Return non-secret SMTP email status for health and UI checks."""
    cfg = reload_runtime_settings()
    configured = is_smtp_configured()
    return {
        "provider": "smtp" if configured else ("sns" if cfg["sns_enabled"] else "none"),
        "smtp_configured": configured,
        "smtp_host": cfg["smtp_host"] if configured else "",
        "smtp_port": cfg["smtp_port"] if configured else None,
        "sns_enabled": cfg["sns_enabled"],
        "message": (
            f"SMTP configured ({cfg['smtp_host']}:{cfg['smtp_port']})"
            if configured
            else "SMTP email not configured. Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, and SMTP_FROM_EMAIL to enable emails."
        ),
    }


def send_email(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    """Send a plain-text email via SMTP without crashing the app if unconfigured or unreachable."""
    recipient = (to_email or "").strip()
    if not recipient or "@" not in recipient:
        return False, "Invalid recipient email address."

    cfg = reload_runtime_settings()
    if not is_smtp_configured():
        msg = (
            "SMTP email is not configured. Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, "
            "SMTP_PASSWORD, and SMTP_FROM_EMAIL in environment variables."
        )
        logger.info("Skipped email to %s: SMTP not configured.", recipient)
        return False, msg

    email_msg = EmailMessage()
    email_msg["Subject"] = subject
    email_msg["From"] = f"{Config.APP_NAME} <{cfg['smtp_from_email']}>"
    email_msg["To"] = recipient
    email_msg.set_content(body)

    context = ssl.create_default_context()
    try:
        if cfg["smtp_use_ssl"]:
            with smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], timeout=15, context=context) as server:
                if cfg["smtp_username"] and cfg["smtp_password"]:
                    server.login(cfg["smtp_username"], cfg["smtp_password"])
                server.send_message(email_msg)
        else:
            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=15) as server:
                server.ehlo()
                if cfg["smtp_use_tls"]:
                    server.starttls(context=context)
                    server.ehlo()
                if cfg["smtp_username"] and cfg["smtp_password"]:
                    server.login(cfg["smtp_username"], cfg["smtp_password"])
                server.send_message(email_msg)

        logger.info("SMTP email sent to %s (subject=%s)", recipient, subject)
        return True, "Email sent successfully."
    except smtplib.SMTPAuthenticationError:
        logger.error("SMTP authentication failed for host %s.", cfg["smtp_host"])
        return False, "SMTP authentication failed. Verify SMTP_USERNAME and SMTP_PASSWORD."
    except Exception as exc:
        logger.error("SMTP send failed (%s): %s", cfg["smtp_host"], type(exc).__name__)
        return False, f"Email delivery failed ({type(exc).__name__}). Check SMTP settings."


def _format_booking_email(event_type: str, booking: dict, is_admin: bool = False) -> tuple[str, str]:
    """Format clear reservation notification subject and body."""
    booking_id = booking.get("booking_id", "N/A")
    guest_name = booking.get("guest_name", "Valued Guest")
    guest_email = booking.get("guest_email", "")
    room_name = booking.get("room_name", "Luxury Suite")
    room_number = booking.get("room_number", "")
    check_in = booking.get("check_in", "")
    check_out = booking.get("check_out", "")
    nights = booking.get("nights", 1)
    total_price = float(booking.get("total_price", 0))
    status = booking.get("status", "Confirmed")

    titles = {
        "BOOKING_CONFIRMED": "Booking Confirmation",
        "BOOKING_CANCELLED": "Booking Cancellation",
        "GUEST_CHECKED_IN": "Check-In Confirmation",
        "GUEST_CHECKED_OUT": "Check-Out & Receipt Summary",
    }
    title = titles.get(event_type, f"Reservation {status}")
    prefix = f"[{Config.APP_NAME} Admin]" if is_admin else f"[{Config.APP_NAME}]"
    subject = f"{prefix} {title} - {booking_id}"

    greeting = (
        f"Hello Hotel Administrator,\n\nA reservation update occurred:"
        if is_admin
        else f"Dear {guest_name},\n\nHere are the details of your reservation at {Config.APP_NAME}:"
    )

    lines = [
        greeting,
        "",
        f"Reservation ID : {booking_id}",
        f"Status         : {status}",
        f"Guest          : {guest_name} ({guest_email})",
        f"Suite          : {room_name} (#{room_number})",
        f"Check-In       : {check_in}",
        f"Check-Out      : {check_out}",
        f"Duration       : {nights} night(s)",
        f"Total Amount   : {Config.CURRENCY_SYMBOL}{total_price:.2f}",
    ]
    if booking.get("special_requests"):
        lines.append(f"Requests       : {booking['special_requests']}")
    lines.extend(
        [
            "",
            f"Warm regards,",
            f"{Config.APP_NAME} Concierge Team",
        ]
    )
    return subject, "\n".join(lines)


def send_booking_emails(event_type: str, booking: dict) -> dict:
    """Send guest and admin SMTP booking notifications cleanly without duplicates."""
    cfg = reload_runtime_settings()
    booking_id = str(booking.get("booking_id", "")).strip()
    guest_email = (booking.get("guest_email") or "").strip().lower()
    admin_email = cfg["admin_email"]

    results = {"guest_sent": False, "admin_sent": False, "configured": is_smtp_configured()}
    if not results["configured"]:
        logger.info("SMTP not configured; skipping booking emails for %s (%s).", event_type, booking_id)
        return results

    if guest_email and event_type in ("BOOKING_CONFIRMED", "BOOKING_CANCELLED"):
        dedup = (event_type, booking_id, f"guest:{guest_email}")
        if not booking_id or _mark_dispatched_once(dedup):
            subj, body = _format_booking_email(event_type, booking, is_admin=False)
            ok, _ = send_email(guest_email, subj, body)
            results["guest_sent"] = ok
            if not ok and booking_id:
                _unmark_dispatched(dedup)

    if admin_email and event_type in ("BOOKING_CONFIRMED", "BOOKING_CANCELLED"):
        dedup = (event_type, booking_id, f"admin:{admin_email}")
        if not booking_id or _mark_dispatched_once(dedup):
            subj, body = _format_booking_email(event_type, booking, is_admin=True)
            ok, _ = send_email(admin_email, subj, body)
            results["admin_sent"] = ok
            if not ok and booking_id:
                _unmark_dispatched(dedup)

    return results


def send_password_reset_email(to_email: str, full_name: str, reset_url: str, expiry_minutes: int) -> tuple[bool, str]:
    """Send a password reset link email via SMTP."""
    subject = f"[{Config.APP_NAME}] Password Reset Request"
    body = (
        f"Hello {full_name or 'Guest'},\n\n"
        f"We received a request to reset the password for your {Config.APP_NAME} account.\n"
        f"Open the link below within {expiry_minutes} minutes to choose a new password:\n\n"
        f"{reset_url}\n\n"
        f"If you did not request this change, you can safely ignore this email.\n\n"
        f"Warm regards,\n{Config.APP_NAME} Security Team"
    )
    return send_email(to_email, subject, body)


def send_contact_inquiry_email(name: str, from_email: str, subject: str, message: str) -> tuple[bool, str]:
    """Forward a guest concierge inquiry to the configured admin email via SMTP."""
    cfg = reload_runtime_settings()
    admin_email = cfg["admin_email"]
    full_subject = f"[{Config.APP_NAME} Inquiry] {subject}"
    body = (
        f"New concierge inquiry submitted on {Config.APP_NAME}:\n\n"
        f"From   : {name} <{from_email}>\n"
        f"Subject: {subject}\n\n"
        f"{message}"
    )
    return send_email(admin_email, full_subject, body)
