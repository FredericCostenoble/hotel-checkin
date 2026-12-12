"""Proces: het planbord van Lighthouse overnemen in de eigen Reservation Manager (fase 1, schaduw).

De robot leest het planbord (alleen lezen, pms/lighthouse.py planboard_stays) van een week geleden tot
[planbord] dagen vooruit, in stukken van CHUNK_DAYS, en bewaart kamers en verblijven in de eigen tabellen
(rm/store.py). Om de [planbord] minuten (standaard 60), in een run die toch al draait: geen extra run.
Wat Lighthouse niet meer toont in die periode (verplaatst, geannuleerd) verdwijnt ook bij ons.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta

from hotel_checkin.core import clock
from hotel_checkin.core.config import hotel_setting
from hotel_checkin.guests import repository as guests
from hotel_checkin.rm import store

TASK = "planbord"
STATE = "planboard_sync"  # RobotState: {"at", "start", "end", "stays", "rooms"}
LABELS_STATE = "planboard_labels"  # RobotState: alle labelnamen die Lighthouse kent (keuzelijst in de monitor)
CHUNK_DAYS = 31
PAST_DAYS = 7
_NO_UNIT = "00000000-0000-0000-0000-000000000000"


def days_ahead(hotel_id: str) -> int:
    return int(hotel_setting(hotel_id, "PLANBORD_DAGEN", default="180", shared=False))


def interval_minutes(hotel_id: str) -> int:
    return int(hotel_setting(hotel_id, "PLANBORD_MINUTEN", default="60", shared=False))


def last_sync(hotel_id: str) -> dict:
    try:
        return json.loads(guests.get_state(hotel_id, STATE) or "{}")
    except ValueError:
        return {}


def known_labels(hotel_id: str) -> list[str]:
    try:
        return json.loads(guests.get_state(hotel_id, LABELS_STATE) or "[]")
    except ValueError:
        return []


def due(hotel_id: str, now: datetime | None = None) -> bool:
    """Is het tijd om het planbord opnieuw over te nemen? 0 minuten = nooit (uitgezet)."""
    minutes = interval_minutes(hotel_id)
    if minutes <= 0:
        return False
    at = last_sync(hotel_id).get("at")
    if not at:
        return True
    now = now or datetime.now(UTC)
    return now - datetime.fromisoformat(at) >= timedelta(minutes=minutes) - timedelta(minutes=5)


def merge(parts: list[dict]) -> tuple[list[dict], list[dict]]:
    """Stukken van het planbord (parse_planboard_stays) samenvoegen tot kamers en verblijven voor de opslag.
    Dagen buiten dienst per kamer worden periodes (van, tot de dag na de laatste dag)."""
    units: dict[str, dict] = {}
    stays: dict[str, dict] = {}
    ooo: dict[str, set[str]] = {}
    for part in parts:
        for unit, u in part.get("units", {}).items():
            units.setdefault(unit, {"unit": unit, "room": u.get("room", ""), "name": u.get("name", ""),
                                    "position": len(units)})
        for s in part.get("stays", []):
            stays.setdefault(s["accommodation"], {
                "id": s["accommodation"], "kind": "stay", "reservation": s["reservation"],
                "unit": "" if s.get("unit") == _NO_UNIT else s.get("unit", ""), "room": s.get("room", ""),
                "arrival": s["arrival"][:10], "departure": s["departure"][:10], "persons": s.get("persons"),
                "labels": sorted(s.get("labels") or []), "guest_name": s.get("guest", "")})
        for o in part.get("out_of_order", []):
            ooo.setdefault(o["unit"], set()).add(o["date"][:10])
    blocks = []
    for unit, days in ooo.items():
        room = (units.get(unit) or {}).get("room", "")
        run: list[date] = []
        for d in sorted(date.fromisoformat(x) for x in days) + [None]:
            if run and (d is None or d != run[-1] + timedelta(days=1)):
                blocks.append({"id": f"ooo-{unit}-{run[0].isoformat()}", "kind": "out_of_order", "reservation": "",
                               "unit": unit, "room": room, "arrival": run[0].isoformat(),
                               "departure": (run[-1] + timedelta(days=1)).isoformat(), "persons": None, "labels": []})
                run = []
            if d is not None:
                run.append(d)
    return list(units.values()), list(stays.values()) + blocks


def run(hotel_id: str, lh=None) -> dict:
    """Het planbord overnemen. lh: een open Lighthouse-sessie, anders wordt er een geopend."""
    from hotel_checkin.pms import lighthouse

    started = datetime.now(UTC)
    today = clock.today(hotel_id)
    start, end = today - timedelta(days=PAST_DAYS), today + timedelta(days=days_ahead(hotel_id))
    try:
        if lh is None:
            with lighthouse.connect(hotel_id) as session:
                return run(hotel_id, session)
        parts = []
        a = start
        while a < end:
            b = min(a + timedelta(days=CHUNK_DAYS), end)
            parts.append(lighthouse.planboard_stays(hotel_id, a, b, lh))
            a = b
        rooms, stays = merge(parts)
        names = sorted({x for p in parts for x in p.get("labels", [])})
        if names:
            guests.set_state(hotel_id, LABELS_STATE, json.dumps(names))
        store.save_rooms(hotel_id, rooms)
        result = store.replace_stays(hotel_id, start.isoformat(), end.isoformat(), stays)
        store.prune_stays(hotel_id, (today - timedelta(days=store.KEEP_DAYS)).isoformat())
        note = (f"planbord {start:%d/%m} tot {end:%d/%m} overgenomen: {len(rooms)} kamers, "
                f"{sum(1 for s in stays if s['kind'] == 'stay')} verblijven, "
                f"{result['changed']} nieuw of gewijzigd, {result['removed']} weg")
        guests.set_state(hotel_id, STATE, json.dumps({"at": datetime.now(UTC).isoformat(timespec="seconds"),
                                                      "start": start.isoformat(), "end": end.isoformat(),
                                                      "stays": result["saved"], "rooms": len(rooms)}))
        guests.log_robot_run(hotel_id, TASK, started, True, result["saved"], result["changed"], note)
        return result
    except Exception as exc:
        logging.exception("%s: planbord overnemen mislukt", hotel_id)
        guests.log_robot_run(hotel_id, TASK, started, False, 0, 0, f"planbord niet overgenomen: {exc}"[:500])
        return {"saved": 0, "changed": 0, "removed": 0, "error": str(exc)}
