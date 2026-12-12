"""Monitor: het planbord van de eigen Reservation Manager (fase 1, alleen lezen).

Kamers en verblijven komen uit rm/store.py (overgenomen uit Lighthouse door processes/planboard_sync.py); naam,
kanaal, status en betaling van de gast uit de reservatie (tabel Reservations), als die er is.
"""

from __future__ import annotations

from datetime import date, timedelta

from hotel_checkin.guests import repository as guests
from hotel_checkin.processes import planboard_sync
from hotel_checkin.rm import store

MAX_DAYS = 92


def view(hotel_id: str, start: str = "", days: int = 21) -> dict:
    from hotel_checkin.core import clock

    first = date.fromisoformat(start) if start else clock.today(hotel_id) - timedelta(days=1)
    days = max(1, min(int(days or 21), MAX_DAYS))
    end = first + timedelta(days=days)
    rooms = store.list_rooms(hotel_id)
    stays = store.list_stays(hotel_id, first.isoformat(), end.isoformat())
    res = {r.reservation_id.lower(): r for r in guests.list_reservations(hotel_id)}
    out = []
    for s in stays:
        r = res.get((s.get("reservation") or "").lower())
        item = {k: s[k] for k in ("id", "kind", "reservation", "unit", "room", "arrival", "departure", "persons", "labels",
                                  "guest_name")}
        if r is not None:
            item.update({
                "reservation": r.reservation_id, "guest": f"{r.guest.first_name} {r.guest.last_name}".strip(),
                "booking_number": r.booking_number or "", "source": r.source or "",
                "status": r.status.value if r.status else "", "pms_status": r.pms_status or "",
                "paid": r.paid, "open_amount": r.open_amount, "rate_plan": r.rate_plan or "",
                "non_refundable": r.non_refundable, "checkin_done": bool(r.checkin_completed_at),
                "room_statuses": r.room_statuses, "has_code": bool(r.access_codes),
            })
        out.append(item)
    sync = planboard_sync.last_sync(hotel_id)
    return {"start": first.isoformat(), "days": days, "rooms": rooms, "stays": out, "synced_at": sync.get("at"),
            "synced_until": sync.get("end"), "interval": planboard_sync.interval_minutes(hotel_id)}
