"""Proces: reservaties uit de Lighthouse Channel Manager overnemen (eigen Reservation Manager).

De bron van de reservaties is een instelling per hotel ([reservaties] bron):
- reservation_manager: zoals vandaag, de robot leest alleen de Reservation Manager (standaard);
- beide: de robot leest ook de Channel Manager, bewaart wat hij vindt (rm/store.py ChannelBookings) en zoekt bij elke
  boeking de reservatie uit de Reservation Manager. De verschillen komen in de monitor. Zo testen we de Channel
  Manager als bron, terwijl de rest van de robot gewoon de Reservation Manager blijft gebruiken.
Later komt "channel_manager": de Reservation Manager niet meer lezen voor reservaties (eerst moeten plaatsen op het
eigen planbord en de betalingen bij ons zitten).

Alleen lezen. Nieuwe boekingen: de lijst van de Channel Manager (nieuwste boeking eerst). Wijzigingen en annuleringen
van oudere boekingen: het nummer uit de meldingsmail van Cubilis (processes/mail_trigger.py, request_numbers).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta

from hotel_checkin.core import hotels
from hotel_checkin.guests import repository as guests
from hotel_checkin.rm import store

TASK = "kanalen"
STATE = "cm_import"  # RobotState: tijdstip van de laatste geslaagde run (ISO)
NUMBERS_STATE = "cm_numbers"  # RobotState: nummers uit de Cubilis-mail om opnieuw te lezen
SOURCES = ("reservation_manager", "beide")
FIRST_DAYS = 30  # eerste run: boekingen van de laatste 30 dagen
OVERLAP = timedelta(hours=2)  # de lijst telt op boekdatum: wat ruimer lezen dan de vorige run


def source(hotel_id: str) -> str:
    value = str((hotels.load_hotel(hotel_id).get("reservaties") or {}).get("bron") or "reservation_manager").strip()
    return value if value in SOURCES else "reservation_manager"


def enabled(hotel_id: str) -> bool:
    return source(hotel_id) != "reservation_manager"


def request_numbers(hotel_id: str, numbers: list[str]) -> None:
    """Nummers uit de meldingsmail (gewijzigd of geannuleerd) bij de volgende run opnieuw lezen."""
    new = {str(n) for n in numbers if n and str(n).isdigit()}
    if not new:
        return
    current = _requested(hotel_id)
    if not new <= current:
        guests.set_state(hotel_id, NUMBERS_STATE, json.dumps(sorted(current | new)))


def _requested(hotel_id: str) -> set[str]:
    try:
        return set(json.loads(guests.get_state(hotel_id, NUMBERS_STATE) or "[]"))
    except ValueError:
        return set()


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


def match(hotel_id: str, b: dict, reservations: list) -> object | None:
    """De reservatie uit de Reservation Manager bij deze boeking: het nummer van het kanaal in de opmerkingen, anders
    dezelfde familienaam met dezelfde aankomst en vertrek, anders dezelfde naam met een overlappende periode."""
    ref = b.get("channel_reference") or ""
    if ref:
        hit = next((r for r in reservations if ref in (r.remarks or "") or ref == (r.booking_number or "")), None)
        if hit:
            return hit
    last = _norm(b.get("last_name"))
    if not last:
        return None
    same = [r for r in reservations if last in (_norm(r.guest.last_name) + _norm(r.guest.first_name))]
    exact = next((r for r in same if (r.arrival.isoformat(), r.departure.isoformat())
                  == (b.get("arrival"), b.get("departure"))), None)
    if exact is not None:
        return exact
    # Datums gewijzigd aan een kant: dezelfde naam met overlappende periode
    return next((r for r in same if r.arrival.isoformat() < (b.get("departure") or "")
                 and r.departure.isoformat() > (b.get("arrival") or "")), None)


def diffs(b: dict, r) -> list[str]:
    """Wat verschilt tussen de Channel Manager en de Reservation Manager (in het Nederlands, voor de monitor)."""
    if r is None:
        return [] if b.get("status") == "cancelled" else ["niet gevonden in de Reservation Manager"]
    out = []
    if (b.get("arrival"), b.get("departure")) != (r.arrival.isoformat(), r.departure.isoformat()):
        out.append(f"datums: Channel Manager {b.get('arrival')} tot {b.get('departure')}, "
                   f"Reservation Manager {r.arrival.isoformat()} tot {r.departure.isoformat()}")
    cancelled_rm = getattr(r.status, "value", str(r.status)) == "cancelled"
    if (b.get("status") == "cancelled") != cancelled_rm:
        out.append("geannuleerd in de Channel Manager" if b.get("status") == "cancelled"
                   else "geannuleerd in de Reservation Manager, niet in de Channel Manager")
    if b.get("rooms") and r.rooms and len(b["rooms"]) != len(r.rooms):
        out.append(f"aantal kamers: Channel Manager {len(b['rooms'])}, Reservation Manager {len(r.rooms)}")
    if b.get("guests") and r.guest_count and int(b["guests"]) != int(r.guest_count):
        out.append(f"personen: Channel Manager {b['guests']}, Reservation Manager {r.guest_count}")
    return out


def _booking(c) -> dict:
    return {"number": c.number, "status": c.status, "channel": c.channel or "", "channel_reference":
            c.channel_reference or "", "booked_at": c.booked_at.isoformat() if c.booked_at else None,
            "arrival": c.arrival.isoformat() if c.arrival else "", "departure": c.departure.isoformat() if c.departure else "",
            "arrival_time": c.arrival_time or "", "first_name": c.guest.first_name if c.guest else "",
            "last_name": c.guest.last_name if c.guest else "", "has_email": bool(c.guest and c.guest.email),
            "guests": c.guests, "nights": c.nights, "total": c.total, "currency": c.currency or "",
            "virtual_card": c.virtual_card, "remarks": (c.remarks or "")[:4000],
            "rooms": [{"room_type_id": r.room_type_id, "room_type": r.room_type, "rate_plan": r.rate_plan or "",
                       "adults": r.adults, "children": r.children, "babies": r.babies, "total": r.total}
                      for r in c.rooms]}


def run(hotel_id: str, lh=None, now: datetime | None = None) -> dict:
    """Nieuwe boekingen en gevraagde nummers uit de Channel Manager lezen en bewaren. Geeft {"read", "new",
    "differences", "unmatched"}; fout = robotlog met de reden, volgende run opnieuw."""
    from hotel_checkin.pms import channel_manager
    from hotel_checkin.pms.channel_manager_browser import ChannelManagerSession

    now = now or datetime.now(UTC)
    started = datetime.now(UTC)
    last = guests.get_state(hotel_id, STATE)
    since = (datetime.fromisoformat(last) - OVERLAP) if last else now - timedelta(days=FIRST_DAYS)
    asked = _requested(hotel_id)
    result = {"read": 0, "new": 0, "differences": 0, "unmatched": 0}
    try:
        with ChannelManagerSession(hotel_id, lh=lh) as cm:
            rows = channel_manager.get_reservations(hotel_id, since, cm)
            numbers = list(dict.fromkeys([r.number for r in rows] + sorted(asked)))
            reservations = guests.list_reservations(hotel_id)
            for number in numbers:
                known = store.get_channel_booking(hotel_id, number)
                b = _booking(channel_manager.get_reservation(hotel_id, number, cm))
                r = match(hotel_id, b, reservations)
                b["match"] = r.reservation_id if r is not None else ""
                b["diffs"] = diffs(b, r)
                store.save_channel_booking(hotel_id, b)
                result["read"] += 1
                result["new"] += known is None
                result["differences"] += bool(b["diffs"]) and r is not None
                result["unmatched"] += r is None and b["status"] != "cancelled"
    except Exception as exc:  # noqa: BLE001 - volgende run opnieuw; de rest van de robot gaat door
        logging.exception("%s: Channel Manager niet gelezen", hotel_id)
        guests.log_robot_run(hotel_id, TASK, started, False, result["read"], result["new"],
                             f"Channel Manager niet gelezen: {type(exc).__name__}: {str(exc)[:300]}")
        return result
    guests.set_state(hotel_id, STATE, now.isoformat())
    if asked:
        guests.set_state(hotel_id, NUMBERS_STATE, json.dumps(sorted(_requested(hotel_id) - asked)))
    store.prune_channel_bookings(hotel_id, (now - timedelta(days=store.KEEP_DAYS)).date().isoformat())
    placed = sync_stays(hotel_id)
    note = (f"{result['read']} boeking(en) gelezen uit de Channel Manager, {result['new']} nieuw"
            + (f", {result['differences']} met verschillen" if result["differences"] else "")
            + (f", {result['unmatched']} niet gevonden in de Reservation Manager" if result["unmatched"] else "")
            + (f"; {placed['saved']} kamer(s) op het planbord bij Niet geplaatst of al door ons geplaatst" if placed["saved"]
               else ""))
    guests.log_robot_run(hotel_id, TASK, started, True, result["read"], result["new"], note)
    return result


def overview(hotel_id: str) -> dict:
    """Voor de monitor: alle bewaarde boekingen met hun verschillen, en de bron."""
    items = store.list_channel_bookings(hotel_id)
    for b in items:
        b.pop("remarks", None)
    return {"source": source(hotel_id), "last_run": guests.get_state(hotel_id, STATE), "bookings": items}


def stay_id(number: str, index: int) -> str:
    return f"cm-{number}-{index}"


def sync_stays(hotel_id: str) -> dict:
    """Boekingen die alleen in de Channel Manager staan (geen reservatie in de Reservation Manager, niet geannuleerd)
    als verblijven op ons planbord, één per kamer, zonder kamer (Niet geplaatst). Het personeel sleept ze naar een
    kamer (een verplaatsing in de monitor, alleen bij ons). Zodra de boeking in de Reservation Manager gevonden wordt
    of geannuleerd is, verdwijnen ze weer (de Reservation Manager toont ze dan zelf)."""
    stays = []
    for b in store.list_channel_bookings(hotel_id):
        if b.get("match") or b.get("status") == "cancelled" or not b.get("arrival") or not b.get("departure"):
            continue
        rooms = b.get("rooms") or [{}]
        for i, room in enumerate(rooms, start=1):
            persons = sum(int(room.get(k) or 0) for k in ("adults", "children", "babies")) or (
                b.get("guests") if len(rooms) == 1 else None)
            stays.append({"id": stay_id(b["number"], i), "kind": "stay", "reservation": f"cm-{b['number']}",
                          "unit": "", "room": "", "arrival": b["arrival"], "departure": b["departure"],
                          "persons": persons, "labels": [],
                          "guest_name": f"{b.get('last_name') or ''} {b.get('first_name') or ''}".strip()})
    return store.replace_channel_stays(hotel_id, stays)
