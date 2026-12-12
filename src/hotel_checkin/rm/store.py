"""Bouwblok: opslag van de eigen Reservation Manager (Azure Table Storage), per hotel.

Tabellen:
- Rooms: een rij per kamer (RowKey = id van de kamer in de bron, bv. Lighthouse-unit). Velden: room (nummer),
  name (kamertype zoals in de bron, bv. SUPERIOR DOUBLE ROOM), position (volgorde op het planbord), source, seen_at.
- Stays: een rij per kamer van een reservatie (RowKey = id van de accommodatie in de bron), of een periode buiten
  dienst (RowKey ooo-<unit>-<van>). Velden: kind (stay of out_of_order), reservation, unit, room, arrival,
  departure (ISO-datums; departure = dag van vertrek, bij buiten dienst de dag erna), persons, labels (JSON-lijst), source, seen_at.

Geen gastgegevens: wie de gast is, staat in de reservatie (tabel Reservations) via het reservatie-id.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from hotel_checkin.guests.repository import _key, _q, _table

T_ROOMS = "Rooms"
T_STAYS = "Stays"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def save_rooms(hotel_id: str, rooms: list[dict], source: str = "lighthouse") -> int:
    """Kamers bewaren of bijwerken: [{"unit", "room", "name", "position"}]. Geeft het aantal terug."""
    t, now = _table(T_ROOMS), _now()
    for r in rooms:
        t.upsert_entity({"PartitionKey": _key(hotel_id), "RowKey": _key(r["unit"]), "unit": r["unit"],
                         "room": r.get("room", ""), "name": r.get("name", ""), "position": int(r.get("position", 0)),
                         "source": source, "seen_at": now})
    return len(rooms)


def list_rooms(hotel_id: str) -> list[dict]:
    rows = _table(T_ROOMS).query_entities(f"PartitionKey eq '{_q(_key(hotel_id))}'")
    out = [{k: e.get(k) for k in ("unit", "room", "name", "position", "seen_at")} for e in rows]
    return sorted(out, key=lambda r: (r.get("position") or 0, r.get("room") or ""))


def _stay_entity(hotel_id: str, s: dict, source: str, now: str) -> dict:
    return {"PartitionKey": _key(hotel_id), "RowKey": _key(s["id"]), "id": s["id"], "kind": s.get("kind", "stay"),
            "reservation": s.get("reservation", ""), "unit": s.get("unit", ""), "room": s.get("room", ""),
            "arrival": s["arrival"], "departure": s["departure"],
            "persons": s.get("persons") if s.get("persons") is not None else -1,
            "labels": json.dumps(s.get("labels") or []), "source": source, "seen_at": now}


def _stay_dict(e) -> dict:
    s = {k: e.get(k) for k in ("id", "kind", "reservation", "unit", "room", "arrival", "departure", "seen_at")}
    p = e.get("persons")
    s["persons"] = None if p is None or int(p) < 0 else int(p)
    s["labels"] = json.loads(e.get("labels") or "[]")
    return s


def list_stays(hotel_id: str, start: str | None = None, end: str | None = None) -> list[dict]:
    """Verblijven (en periodes buiten dienst) die overlappen met [start, end) (ISO-datums; leeg = alles)."""
    rows = _table(T_STAYS).query_entities(f"PartitionKey eq '{_q(_key(hotel_id))}'")
    out = [_stay_dict(e) for e in rows]
    if start:
        out = [s for s in out if s["departure"] > start]
    if end:
        out = [s for s in out if s["arrival"] < end]
    return sorted(out, key=lambda s: (s["arrival"], s["room"] or ""))


def replace_stays(hotel_id: str, start: str, end: str, stays: list[dict], source: str = "lighthouse") -> dict:
    """Het planbord voor [start, end) vervangen door wat de bron nu toont: nieuwe en gewijzigde verblijven bewaren,
    verblijven in die periode die de bron niet meer toont (verplaatst naar een andere accommodatie, geannuleerd)
    weghalen. Verblijven die maar gedeeltelijk in de periode vallen, worden alleen weggehaald als ze er volledig in
    lagen (anders zag de bron ze misschien niet). Geeft {"saved", "changed", "removed"}."""
    t, now = _table(T_STAYS), _now()
    old = {s["id"]: s for s in list_stays(hotel_id, start, end)}
    changed = 0
    keys = ("kind", "reservation", "unit", "room", "arrival", "departure", "persons", "labels")
    for s in stays:
        prev = old.get(s["id"])
        if prev is None or any(prev.get(k) != (s.get(k) if k != "labels" else sorted(s.get(k) or []))
                               for k in keys if k != "kind") or prev["kind"] != s.get("kind", "stay"):
            changed += 1
        t.upsert_entity(_stay_entity(hotel_id, {**s, "labels": sorted(s.get("labels") or [])}, source, now))
    seen = {s["id"] for s in stays}
    removed = 0
    for sid, s in old.items():
        if sid not in seen and s["arrival"] >= start and s["departure"] <= end:
            t.delete_entity(_key(hotel_id), _key(sid))
            removed += 1
    return {"saved": len(stays), "changed": changed, "removed": removed}
