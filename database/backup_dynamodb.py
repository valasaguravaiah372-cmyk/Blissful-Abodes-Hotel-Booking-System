"""Export a full JSON backup of Blissful Abodes AWS DynamoDB tables."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from config import reload_aws_settings
from database import dynamodb


def run_backup() -> int:
    """Read all items from Users, Rooms, and Bookings tables and save a timestamped backup."""
    aws = reload_aws_settings()
    ok, status_msg = dynamodb.verify_dynamodb_connection()
    if not ok:
        print(f"Backup aborted: {status_msg}")
        return 1

    users = dynamodb.list_users()
    rooms = dynamodb.list_rooms()
    bookings = dynamodb.list_bookings()

    backup_payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "region": aws["aws_default_region"],
        "tables": {
            aws["users_table"]: users,
            aws["rooms_table"]: rooms,
            aws["bookings_table"]: bookings,
        },
        "counts": {
            "users": len(users),
            "rooms": len(rooms),
            "bookings": len(bookings),
        },
    }

    backup_dir = Path(__file__).resolve().parent.parent / "backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_file = backup_dir / f"dynamodb_backup_{stamp}.json"
    out_file.write_text(json.dumps(backup_payload, indent=2), encoding="utf-8")

    print(
        f"Backup saved to {out_file} "
        f"(users={len(users)}, rooms={len(rooms)}, bookings={len(bookings)})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(run_backup())
