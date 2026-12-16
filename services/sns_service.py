"""AWS SNS notification service for Blissful Abodes email, admin alerts, and SMS."""

import logging
import re
import threading
import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from config import Config, reload_aws_settings

logger = logging.getLogger(__name__)

_SNS_BOTO_CONFIG = BotoConfig(
    connect_timeout=8,
    read_timeout=15,
    retries={"max_attempts": 3, "mode": "standard"},
)

# Thread-safe in-process deduplication guard to prevent duplicate notifications per booking event
_notify_lock = threading.Lock()
_dispatched_events: set[tuple[str, str]] = set()
_MAX_TRACKED_EVENTS = 5000


def _mark_dispatched_once(event_key: tuple[str, str]) -> bool:
    """Return True if this event has not been dispatched yet, else False."""
    with _notify_lock:
        if event_key in _dispatched_events:
            return False
        if len(_dispatched_events) >= _MAX_TRACKED_EVENTS:
            _dispatched_events.clear()
        _dispatched_events.add(event_key)
        return True


def _unmark_dispatched(event_key: tuple[str, str]) -> None:
    """Release deduplication lock when publish failed before delivery."""
    with _notify_lock:
        _dispatched_events.discard(event_key)


def _extract_topic_region(topic_arn: str, default_region: str) -> str:
    """Extract AWS region from an SNS Topic ARN when present."""
    parts = (topic_arn or "").split(":")
    if len(parts) >= 4 and parts[2] == "sns" and parts[3]:
        return parts[3]
    return default_region


def normalize_e164_phone(phone: str) -> str | None:
    """Normalize a phone string into E.164 (+<digits>) format for AWS SNS SMS."""
    cleaned = re.sub(r"[^\d+]", "", (phone or "").strip())
    if not cleaned:
        return None
    if not cleaned.startswith("+"):
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) == 10:
            cleaned = f"+91{digits}"
        elif len(digits) > 10:
            cleaned = f"+{digits}"
        else:
            return None
    return cleaned if re.match(r"^\+[1-9]\d{7,14}$", cleaned) else None


def get_sns_client(region_override: str | None = None):
    """Create a boto3 SNS client using EC2 IAM Role or latest .env credentials."""
    aws = reload_aws_settings()
    region = region_override or _extract_topic_region(
        aws["sns_topic_arn"], aws["aws_default_region"]
    )
    kwargs = {"region_name": region, "config": _SNS_BOTO_CONFIG}
    if aws["aws_access_key_id"] and aws["aws_secret_access_key"]:
        kwargs["aws_access_key_id"] = aws["aws_access_key_id"]
        kwargs["aws_secret_access_key"] = aws["aws_secret_access_key"]
    return boto3.client("sns", **kwargs)


def _log_sns_error(context_label: str, topic_arn: str, exc: Exception) -> None:
    """Log actionable SNS errors without ever exposing secret credentials."""
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "ClientError")
        if code in ("AuthorizationError", "AuthorizationErrorException", "AccessDeniedException"):
            logger.error(
                "AWS SNS IAM permission error during %s on topic '%s': grant sns:Publish to the IAM user/role.",
                context_label,
                topic_arn,
            )
            return
        if code in ("NotFound", "NotFoundException"):
            logger.error(
                "AWS SNS topic not found during %s: verify SNS_TOPIC_ARN '%s' and region.",
                context_label,
                topic_arn,
            )
            return
    logger.error("AWS SNS %s failed: %s", context_label, type(exc).__name__)


def _build_subject_and_message(event_type: str, booking: dict) -> tuple[str, str]:
    """Build a concise AWS SNS subject (<=100 chars) and detailed email body."""
    booking_id = booking.get("booking_id", "N/A")
    guest_name = booking.get("guest_name", "Valued Guest")
    guest_email = booking.get("guest_email", "")
    room_name = booking.get("room_name", "Luxury Suite")
    room_number = booking.get("room_number", "")
    check_in = booking.get("check_in", "")
    check_out = booking.get("check_out", "")
    nights = booking.get("nights", 1)
    total_price = float(booking.get("total_price", 0))
    status = booking.get("status", "Updated")

    event_titles = {
        "BOOKING_CONFIRMED": ("Guest Booking Confirmation", "Guest + Concierge"),
        "ADMIN_NEW_BOOKING": ("Hotel Admin New-Booking Alert", "Hotel Admin + Staff"),
        "BOOKING_CANCELLED": ("Booking Cancellation Alert", "Guest + Staff + Admin"),
        "GUEST_CHECKED_IN": ("Staff Check-In Notification", "Staff + Admin"),
        "GUEST_CHECKED_OUT": ("Staff Check-Out & Housekeeping Alert", "Staff + Admin"),
    }
    readable_event, audience = event_titles.get(
        event_type, (f"Reservation {status}", "Admin + Staff")
    )

    subject = f"[{Config.APP_NAME}] {readable_event} - {booking_id}"[:100]

    lines = [
        f"Blissful Abodes Hotel & Resort — {readable_event}",
        f"Notification Audience : {audience}",
        "=" * 56,
        f"Reservation ID        : {booking_id}",
        f"Status                : {status}",
        f"Guest                 : {guest_name} ({guest_email})",
        f"Suite                 : {room_name} (#{room_number})",
        f"Check-In Date         : {check_in}",
        f"Check-Out Date        : {check_out}",
        f"Stay Duration         : {nights} night(s)",
        f"Total Amount          : {Config.CURRENCY_SYMBOL}{total_price:.2f}",
    ]

    if booking.get("special_requests"):
        lines.append(f"Special Requests      : {booking['special_requests']}")

    lines.extend(
        [
            "",
            "Thank you for choosing Blissful Abodes.",
            "24/7 Concierge: concierge@blissfulabodes.com",
        ]
    )

    return subject, "\n".join(lines)


def publish_booking_event(event_type: str, booking: dict) -> str | None:
    """Publish a booking lifecycle notification to the configured AWS SNS topic."""
    aws = reload_aws_settings()
    if not aws["sns_enabled"]:
        logger.info("SNS_ENABLED is False; skipped publishing %s.", event_type)
        return None

    if not aws["sns_topic_arn"]:
        logger.warning("SNS_TOPIC_ARN is not configured; cannot publish %s.", event_type)
        return None

    booking_id = str(booking.get("booking_id", "")).strip()
    dedup_key = (event_type, booking_id) if booking_id else None
    if dedup_key and not _mark_dispatched_once(dedup_key):
        logger.info("Prevented duplicate SNS notification for %s (%s).", event_type, booking_id)
        return None

    subject, message = _build_subject_and_message(event_type, booking)
    client = get_sns_client()

    try:
        response = client.publish(
            TopicArn=aws["sns_topic_arn"],
            Subject=subject,
            Message=message,
            MessageAttributes={
                "event_type": {
                    "DataType": "String",
                    "StringValue": event_type,
                }
            },
        )
        message_id = response.get("MessageId")
        logger.info("SNS notification sent (%s, %s): MessageId=%s", event_type, booking_id, message_id)
        return message_id
    except (ClientError, BotoCoreError) as exc:
        if dedup_key:
            _unmark_dispatched(dedup_key)
        _log_sns_error(f"publish({event_type})", aws["sns_topic_arn"], exc)
        return None


def publish_admin_alert(title: str, details: str, dedup_id: str | None = None) -> str | None:
    """Publish an administrative operational alert to AWS SNS."""
    aws = reload_aws_settings()
    if not aws["sns_enabled"] or not aws["sns_topic_arn"]:
        return None

    dedup_key = ("ADMIN_ALERT", dedup_id) if dedup_id else None
    if dedup_key and not _mark_dispatched_once(dedup_key):
        logger.info("Prevented duplicate admin alert for %s.", dedup_id)
        return None

    subject = f"[{Config.APP_NAME} Admin Alert] {title}"[:100]
    body = (
        f"Blissful Abodes Administrative Alert\n"
        f"Admin Recipient: {aws['admin_email']}\n"
        f"{'=' * 44}\n{details}"
    )
    try:
        resp = get_sns_client().publish(
            TopicArn=aws["sns_topic_arn"],
            Subject=subject,
            Message=body,
            MessageAttributes={
                "event_type": {"DataType": "String", "StringValue": "ADMIN_ALERT"}
            },
        )
        msg_id = resp.get("MessageId")
        logger.info("SNS admin alert sent (%s): MessageId=%s", title, msg_id)
        return msg_id
    except (ClientError, BotoCoreError) as exc:
        if dedup_key:
            _unmark_dispatched(dedup_key)
        _log_sns_error("admin_alert", aws["sns_topic_arn"], exc)
        return None


def send_sms_notification(phone_number: str, message: str) -> str | None:
    """Send a transactional SMS via AWS SNS when SNS_SMS_ENABLED is True."""
    aws = reload_aws_settings()
    if not aws["sns_enabled"] or not aws["sns_sms_enabled"]:
        return None

    e164_phone = normalize_e164_phone(phone_number)
    if not e164_phone:
        logger.warning("Skipped SMS: invalid or unformatted phone number.")
        return None

    try:
        resp = get_sns_client(region_override=aws["aws_default_region"]).publish(
            PhoneNumber=e164_phone,
            Message=message[:160],
            MessageAttributes={
                "AWS.SNS.SMS.SMSType": {
                    "DataType": "String",
                    "StringValue": "Transactional",
                }
            },
        )
        msg_id = resp.get("MessageId")
        logger.info("AWS SNS SMS sent to ***%s: MessageId=%s", e164_phone[-4:], msg_id)
        return msg_id
    except (ClientError, BotoCoreError) as exc:
        logger.warning("AWS SNS SMS failed (non-blocking): %s", type(exc).__name__)
        return None


def check_sns_health() -> dict:
    """Verify AWS SNS topic availability and subscription count."""
    aws = reload_aws_settings()
    if not aws["sns_topic_arn"]:
        return {
            "configured": False,
            "enabled": aws["sns_enabled"],
            "sms_enabled": aws["sns_sms_enabled"],
            "error": "Missing SNS_TOPIC_ARN",
        }
    try:
        attrs = (
            get_sns_client()
            .get_topic_attributes(TopicArn=aws["sns_topic_arn"])
            .get("Attributes", {})
        )
        return {
            "configured": True,
            "enabled": aws["sns_enabled"],
            "sms_enabled": aws["sns_sms_enabled"],
            "topic_region": _extract_topic_region(
                aws["sns_topic_arn"], aws["aws_default_region"]
            ),
            "confirmed_subscriptions": int(attrs.get("SubscriptionsConfirmed", 0)),
            "pending_subscriptions": int(attrs.get("SubscriptionsPending", 0)),
        }
    except Exception as exc:
        return {
            "configured": True,
            "enabled": aws["sns_enabled"],
            "sms_enabled": aws["sns_sms_enabled"],
            "error": f"{type(exc).__name__}: {exc}",
        }


def send_test_notification() -> None:
    """Send sample test notifications to verify AWS SNS connectivity."""
    sample_booking = {
        "booking_id": "BK-TESTSNS1",
        "guest_name": "Sophia Carter",
        "guest_email": "guest@blissfulabodes.com",
        "room_name": "Azure Ocean Deluxe",
        "room_number": "201",
        "check_in": "2026-12-24",
        "check_out": "2026-12-27",
        "nights": 3,
        "total_price": 1041.60,
        "status": "Confirmed",
        "special_requests": "SNS integration test alert",
    }
    health = check_sns_health()
    print("SNS Health:", health)
    msg_id = publish_booking_event("BOOKING_CONFIRMED", sample_booking)
    if msg_id:
        print(f"Success! Test SNS notification sent. MessageId: {msg_id}")
    else:
        print(
            "Notification was not sent. Check SNS_ENABLED=True, SNS_TOPIC_ARN, and AWS IAM permissions."
        )


if __name__ == "__main__":
    send_test_notification()
