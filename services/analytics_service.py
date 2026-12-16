"""Booking statistics and revenue analytics for the Admin dashboard."""

from collections import defaultdict
from database import dynamodb


def get_admin_analytics() -> dict:
    """Compute revenue, occupancy, account totals, and category performance."""
    rooms = dynamodb.list_rooms()
    bookings = dynamodb.list_bookings()
    users = dynamodb.list_users()

    total_rooms = len(rooms)
    available_rooms = sum(1 for r in rooms if r.get("status") == "Available")
    occupied_rooms = sum(1 for r in rooms if r.get("status") == "Occupied")
    occupancy_rate = round((occupied_rooms / total_rooms) * 100, 1) if total_rooms else 0.0

    confirmed_bookings = sum(1 for b in bookings if b.get("status") == "Confirmed")
    checked_in_bookings = sum(1 for b in bookings if b.get("status") == "Checked-In")
    cancelled_bookings = sum(1 for b in bookings if b.get("status") == "Cancelled")

    revenue_bookings = [b for b in bookings if b.get("status") != "Cancelled"]
    total_revenue = round(sum(float(b.get("total_price", 0)) for b in revenue_bookings), 2)

    cat_totals = defaultdict(lambda: {"revenue": 0.0, "count": 0})
    for b in revenue_bookings:
        cat = b.get("room_category") or "Other"
        cat_totals[cat]["revenue"] += float(b.get("total_price", 0))
        cat_totals[cat]["count"] += 1

    revenue_by_category = []
    for cat, stats in cat_totals.items():
        rev = round(stats["revenue"], 2)
        share_pct = round((rev / total_revenue) * 100, 1) if total_revenue > 0 else 0.0
        revenue_by_category.append(
            {
                "category": cat,
                "revenue": rev,
                "count": stats["count"],
                "share_pct": share_pct,
            }
        )
    revenue_by_category.sort(key=lambda item: item["revenue"], reverse=True)

    recent_bookings = sorted(
        bookings, key=lambda b: b.get("created_at", ""), reverse=True
    )[:6]

    total_guests = sum(1 for u in users if u.get("role") == "guest")
    total_staff = sum(1 for u in users if u.get("role") in ("staff", "admin"))

    return {
        "total_revenue": total_revenue,
        "total_bookings": len(bookings),
        "confirmed_bookings": confirmed_bookings,
        "checked_in_bookings": checked_in_bookings,
        "cancelled_bookings": cancelled_bookings,
        "total_rooms": total_rooms,
        "available_rooms": available_rooms,
        "occupancy_rate": occupancy_rate,
        "total_guests": total_guests,
        "total_staff": total_staff,
        "revenue_by_category": revenue_by_category,
        "recent_bookings": recent_bookings,
    }
