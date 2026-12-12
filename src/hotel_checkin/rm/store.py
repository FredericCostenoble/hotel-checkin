"""Bouwblok: opslag van de eigen Reservation Manager, per hotel: Azure SQL als die ingesteld is (db/), anders Azure
Table Storage. Zelfde tabellen en velden in beide.

Tabellen:
- Rooms: een rij per kamer (RowKey = id van de kamer in de bron, bv. Lighthouse-unit). Velden: room (nummer),
  name (kamertype zoals in de bron, bv. SUPERIOR DOUBLE ROOM), position (volgorde op het planbord), source, seen_at.
- Stays: een rij per kamer van een reservatie (RowKey = id van de accommodatie in de bron), of een periode buiten
  dienst (RowKey ooo-<unit>-<van>). Velden: kind (stay of out_of_order), reservation, unit, room, arrival,
  departure (ISO-datums; departure = dag van vertrek, bij buiten dienst de dag erna), persons, labels (JSON-lijst),
  guest_name (naam op het planbord, voor reservaties die de robot nog niet in Reservations bewaarde), source, seen_at.
Verblijven worden opgeruimd KEEP_DAYS na vertrek (prune_stays).
  Eigen periodes buiten dienst (gezet in de monitor) staan er ook, met source = "monitor": het overnemen uit
  Lighthouse laat ze staan.
  Boekingen die alleen in de Channel Manager staan (geen reservatie in de Reservation Manager) staan er ook, met
  source = "channel_manager" en id cm-<nummer>-<kamer>: niet geplaatst tot iemand ze op ons planbord naar een kamer
  sleept (processes/cm_import.py, sync_stays).
- ChannelBookings: reservaties zoals de Channel Manager ze kent (processes/cm_import.py), per nummer van de
  Channel Manager, met de gevonden reservatie uit de Reservation Manager (match) en de verschillen (diffs).
- PlanboardEdits: elke wijziging in de monitor (label aan of uit, buiten dienst), met wie, wanneer en of ze al naar
  Lighthouse gestuurd is (mirror: pending, done, local, manual, error). Zo is onze opslag de bron: een label dat nog
  niet in Lighthouse staat, blijft zichtbaar (effective_labels).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from hotel_checkin.guests.repository import _key, _q
from hotel_checkin.guests.repository import _table as _storage_table

T_ROOMS = "Rooms"
T_STAYS = "Stays"
T_EDITS = "PlanboardEdits"
T_CHANNEL = "ChannelBookings"
KEEP_DAYS = 60


def _table(name: str):
    """Azure SQL als die ingesteld is (db/__init__.py), anders Table Storage. De eerste keer worden de rijen uit
    Table Storage overgenomen (db/tables.py)."""
    from hotel_checkin import db

    if db.enabled():
        return db.table(name)
    return _storage_table(name)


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
            "labels": json.dumps(s.get("labels") or []), "guest_name": s.get("guest_name") or "",
            "source": source, "seen_at": now}


def _stay_dict(e) -> dict:
    s = {k: e.get(k) for k in ("id", "kind", "reservation", "unit", "room", "arrival", "departure", "seen_at")}
    s["guest_name"] = e.get("guest_name") or ""
    s["source"] = e.get("source") or ""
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
    keys = ("kind", "reservation", "unit", "room", "arrival", "departure", "persons", "labels", "guest_name")
    for s in stays:
        prev = old.get(s["id"])
        new = {**{k: s.get(k) for k in keys}, "kind": s.get("kind", "stay"), "labels": sorted(s.get("labels") or []),
               "guest_name": s.get("guest_name") or ""}
        if prev is None or any(prev.get(k) != new[k] for k in keys):
            changed += 1
        t.upsert_entity(_stay_entity(hotel_id, {**s, "labels": sorted(s.get("labels") or [])}, source, now))
    seen = {s["id"] for s in stays}
    removed = 0
    for sid, s in old.items():
        if sid not in seen and s["arrival"] >= start and s["departure"] <= end and s.get("source", source) == source:
            t.delete_entity(_key(hotel_id), _key(sid))
            removed += 1
    return {"saved": len(stays), "changed": changed, "removed": removed}


def prune_stays(hotel_id: str, before: str) -> int:
    """Verblijven die voor `before` (ISO-datum) vertrokken, weghalen (gastgegevens niet langer dan nodig)."""
    t, n = _table(T_STAYS), 0
    for s in list_stays(hotel_id):
        if s["departure"] < before:
            t.delete_entity(_key(hotel_id), _key(s["id"]))
            n += 1
    return n


def get_stay(hotel_id: str, stay_id: str) -> dict | None:
    try:
        return _stay_dict(_table(T_STAYS).get_entity(_key(hotel_id), _key(stay_id)))
    except Exception:  # noqa: BLE001 - niet gevonden
        return None


def add_block(hotel_id: str, unit: str, room: str, start: str, end: str, note: str = "") -> dict:
    """Eigen periode buiten dienst [start, end) (end = de dag erna), gezet in de monitor."""
    import uuid

    block = {"id": f"own-ooo-{uuid.uuid4().hex[:12]}", "kind": "out_of_order", "reservation": "", "unit": unit,
             "room": room, "arrival": start, "departure": end, "persons": None, "labels": [], "guest_name": note}
    _table(T_STAYS).upsert_entity(_stay_entity(hotel_id, block, "monitor", _now()))
    return block


def remove_block(hotel_id: str, block_id: str) -> bool:
    s = get_stay(hotel_id, block_id)
    if not s or s.get("source") != "monitor" or s["kind"] != "out_of_order":
        return False
    _table(T_STAYS).delete_entity(_key(hotel_id), _key(block_id))
    return True


# ---------------------------------------------------------------- wijzigingen in de monitor

def add_edit(hotel_id: str, edit: dict) -> dict:
    """Een wijziging bewaren: {"kind": "label" | "out_of_order" | "out_of_order_remove", "stay", "reservation",
    "label", "on", "unit", "start", "end", "by", "mirror"}. Geeft de bewaarde wijziging terug (met id en at)."""
    import uuid

    now = datetime.now(UTC)
    e = {**edit, "id": f"{now:%Y%m%d%H%M%S%f}-{uuid.uuid4().hex[:6]}", "at": now.isoformat(timespec="seconds")}
    entity = {"PartitionKey": _key(hotel_id), "RowKey": _key(e["id"])}
    entity.update({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in e.items()
                   if v is not None})
    _table(T_EDITS).upsert_entity(entity)
    return e


def list_edits(hotel_id: str, mirror: str | None = None) -> list[dict]:
    rows = _table(T_EDITS).query_entities(f"PartitionKey eq '{_q(_key(hotel_id))}'")
    out = [{k: v for k, v in e.items() if k not in ("PartitionKey", "RowKey") and not k.startswith("_")
            and not hasattr(v, "tzinfo")} for e in rows]
    if mirror:
        out = [e for e in out if e.get("mirror") == mirror]
    return sorted(out, key=lambda e: e["id"])


def set_mirror(hotel_id: str, edit_id: str, state: str, note: str = "") -> None:
    t = _table(T_EDITS)
    e = t.get_entity(_key(hotel_id), _key(edit_id))
    e["mirror"], e["mirror_note"], e["mirrored_at"] = state, note[:500], _now()
    t.upsert_entity(e)


def effective_labels(stay: dict, edits: list[dict]) -> list[str]:
    """Labels zoals wij ze kennen: die van de bron, plus de wijzigingen in de monitor die de bron nog niet kan tonen
    (nog niet doorgestuurd, alleen bij ons, of doorgestuurd na het laatste overnemen)."""
    labels = list(stay.get("labels") or [])
    for e in edits:
        if e.get("kind") != "label" or e.get("stay") != stay.get("id"):
            continue
        if e.get("mirror") == "done" and (e.get("mirrored_at") or "") <= (stay.get("seen_at") or ""):
            continue  # al in Lighthouse en sindsdien overgenomen: de bron toont het zelf
        if e.get("on") in (True, "true", 1) and e["label"] not in labels:
            labels.append(e["label"])
        elif e.get("on") in (False, "false", 0) and e["label"] in labels:
            labels.remove(e["label"])
    return sorted(labels)


def effective_unit(stay: dict, edits: list[dict]) -> str:
    """Kamer zoals wij ze kennen: de laatste verplaatsing in de monitor, zolang de bron nog op de kamer van voor die
    verplaatsing staat. Staat de bron al op een andere kamer (doorgestuurd en overgenomen, of in Lighthouse zelf
    verplaatst), dan geldt de bron."""
    unit = stay.get("unit") or ""
    for e in edits:
        if e.get("kind") == "move" and e.get("stay") == stay.get("id") and e.get("from_unit") == unit:
            unit = e.get("to_unit") or unit
    return unit


def effective_dates(stay: dict, edits: list[dict]) -> tuple[str, str]:
    """Aankomst en vertrek zoals wij ze kennen: de laatste datumwijziging in de monitor, zolang de bron nog de datums
    van voor die wijziging toont (zelfde regel als effective_unit)."""
    arrival, departure = stay.get("arrival") or "", stay.get("departure") or ""
    for e in edits:
        if (e.get("kind") == "dates" and e.get("stay") == stay.get("id")
                and (e.get("from_arrival"), e.get("from_departure")) == (arrival, departure)):
            arrival, departure = e["to_arrival"], e["to_departure"]
    return arrival, departure


def effective(stay: dict, edits: list[dict]) -> dict:
    """Het verblijf met kamer, datums en labels zoals wij ze kennen (bron + wijzigingen in de monitor)."""
    s = dict(stay)
    s["unit"] = effective_unit(stay, edits)
    s["arrival"], s["departure"] = effective_dates(stay, edits)
    s["labels"] = effective_labels(stay, edits)
    return s


def occupied(hotel_id: str, unit: str, arrival: str, departure: str, exclude: str, edits: list[dict]) -> bool:
    """Is de kamer in [arrival, departure) bezet (verblijf of buiten dienst), volgens wat wij kennen?"""
    for other in list_stays(hotel_id):
        if other["id"] == exclude:
            continue
        o = effective(other, edits)
        if o["unit"] == unit and o["arrival"] < departure and o["departure"] > arrival:
            return True
    return False


def prune_edits(hotel_id: str, before: str) -> int:
    """Afgehandelde wijzigingen ouder dan `before` (ISO) weghalen; wat nog doorgestuurd moet worden blijft."""
    t, n = _table(T_EDITS), 0
    for e in list_edits(hotel_id):
        if e.get("at", "") < before and e.get("mirror") != "pending":
            t.delete_entity(_key(hotel_id), _key(e["id"]))
            n += 1
    return n


# ---------------------------------------------------------------- reservaties uit de Channel Manager

_CB_JSON = ("rooms", "diffs")


def save_channel_booking(hotel_id: str, b: dict) -> None:
    """Een reservatie uit de Channel Manager bewaren of bijwerken (sleutel: number)."""
    entity = {"PartitionKey": _key(hotel_id), "RowKey": _key(str(b["number"])), "seen_at": _now()}
    entity.update({k: (json.dumps(v) if k in _CB_JSON else v) for k, v in b.items() if v is not None})
    _table(T_CHANNEL).upsert_entity(entity)


def _cb_dict(e) -> dict:
    d = {k: v for k, v in e.items() if k not in ("PartitionKey", "RowKey") and not k.startswith("_")
         and not hasattr(v, "tzinfo")}
    for k in _CB_JSON:
        d[k] = json.loads(d.get(k) or "[]")
    return d


def get_channel_booking(hotel_id: str, number: str) -> dict | None:
    try:
        return _cb_dict(_table(T_CHANNEL).get_entity(_key(hotel_id), _key(str(number))))
    except Exception:  # noqa: BLE001 - niet gevonden
        return None


def list_channel_bookings(hotel_id: str) -> list[dict]:
    rows = _table(T_CHANNEL).query_entities(f"PartitionKey eq '{_q(_key(hotel_id))}'")
    return sorted((_cb_dict(e) for e in rows), key=lambda b: (b.get("arrival") or "", b.get("number") or ""))


def prune_channel_bookings(hotel_id: str, before: str) -> int:
    """Reservaties met vertrek voor `before` (ISO) weghalen."""
    t, n = _table(T_CHANNEL), 0
    for b in list_channel_bookings(hotel_id):
        if (b.get("departure") or "9999") < before:
            t.delete_entity(_key(hotel_id), _key(str(b["number"])))
            n += 1
    return n


def replace_channel_stays(hotel_id: str, stays: list[dict]) -> dict:
    """Alle verblijven uit de Channel Manager (source channel_manager) vervangen door deze lijst."""
    return replace_stays(hotel_id, "0000-01-01", "9999-12-31", stays, source="channel_manager")
