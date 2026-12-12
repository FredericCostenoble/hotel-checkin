"""Proces: wijzigingen op het eigen planbord (monitor) ook naar Lighthouse Reservation Manager sturen.

Onze opslag is de bron (rm/store.py, PlanboardEdits). Staan [naar_lighthouse] alles en labels aan
(core/pms_copy.py), dan zet de robot elk nieuw of weggehaald label ook in Lighthouse (pms/lighthouse.py set_labels), bij de volgende
run. Staat hij uit, dan blijft de wijziging alleen bij ons (mirror = local).

- Alleen schrijven waar het mag (core/safety.py may_write_pms: PRD, of een testgast buiten PRD). Mag het niet, dan
  blijft de wijziging bij ons (mirror = local) met de reden.
- Buiten dienst: Lighthouse heeft daar geen gekend formulier voor de robot; die periode moet het hotel voorlopig
  ook zelf in Lighthouse zetten (mirror = manual, de monitor zegt het).
- Lighthouse bewaart per kamer de hele lijst labels: de robot leest eerst wat er staat en voegt alleen toe of
  haalt alleen weg (bestaande labels blijven).
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

from hotel_checkin.core import pms_copy, safety
from hotel_checkin.guests import repository as guests
from hotel_checkin.rm import store

TASK = "planbord_lighthouse"
KIND = "labels"
_KINDS = {"move": "kamer", "dates": "datums"}  # soort wijziging -> schakelaar in [naar_lighthouse]


def enabled(hotel_id: str) -> bool:
    return pms_copy.allowed(hotel_id, KIND)


def initial_state(hotel_id: str, kind: str) -> str:
    """Toestand van een nieuwe wijziging: pending (de robot stuurt ze door), local (schakelaar uit) of manual
    (buiten dienst: het hotel zet het zelf in Lighthouse)."""
    if kind == "label":
        return "pending" if enabled(hotel_id) else "local"
    if kind in _KINDS:
        return "pending" if pms_copy.allowed(hotel_id, _KINDS[kind]) else "local"
    return "manual"


def pending(hotel_id: str) -> list[dict]:
    return store.list_edits(hotel_id, mirror="pending")


def _names(hotel_id: str, reservation_id: str, stay: dict) -> tuple[str, str]:
    r = guests.get_reservation(hotel_id, reservation_id) if reservation_id else None
    if r is not None:
        return r.guest.first_name, r.guest.last_name
    parts = (stay.get("guest_name") or "").split()
    return (" ".join(parts[1:]), parts[0]) if parts else ("", "")  # planbord: "Achternaam Voornaam"


def run(hotel_id: str, lh=None) -> dict:
    """Openstaande wijzigingen (labels, andere kamer) naar Lighthouse sturen. Geeft {"done", "local", "errors"}."""
    from hotel_checkin.pms import lighthouse

    todo = pending(hotel_id)
    result = {"done": 0, "local": 0, "errors": 0}
    if not todo:
        return result
    if lh is None:
        with lighthouse.connect(hotel_id) as session:
            return run(hotel_id, session)
    started = datetime.now(UTC)
    notes = []
    for e in todo:
        try:
            kind = _KINDS.get(e.get("kind"), KIND)
            if not pms_copy.allowed(hotel_id, kind):
                store.set_mirror(hotel_id, e["id"], "local", f"Naar Lighthouse: {kind} (of alles) staat uit")
                result["local"] += 1
                continue
            stay = store.get_stay(hotel_id, e.get("stay", ""))
            if stay is None:
                store.set_mirror(hotel_id, e["id"], "error", "verblijf niet meer op het planbord")
                result["errors"] += 1
                continue
            if stay.get("source") == "channel_manager":  # nog niet in de Reservation Manager: niets om te zetten
                store.set_mirror(hotel_id, e["id"], "local", "boeking staat nog niet in de Reservation Manager")
                result["local"] += 1
                continue
            first, last = _names(hotel_id, stay["reservation"], stay)
            if not safety.may_write_pms(hotel_id, first, last):
                store.set_mirror(hotel_id, e["id"], "local", "niet naar Lighthouse: buiten PRD alleen voor testgasten,"
                                 " of de zelftest van Lighthouse vond een probleem")
                result["local"] += 1
                continue
            if e.get("kind") in _KINDS:
                note = (_move if e["kind"] == "move" else _dates)(hotel_id, e, stay, lighthouse, lh)
                if note.startswith("fout"):
                    store.set_mirror(hotel_id, e["id"], "error", note)
                    result["errors"] += 1
                else:
                    store.set_mirror(hotel_id, e["id"], "done", note)
                    result["done"] += 1
                    notes.append(f"kamer {e.get('from_room') or '?'} naar {e.get('to_room') or '?'}" if e["kind"] == "move"
                                 else f"datums {e.get('to_arrival')} tot {e.get('to_departure')}")
                continue
            board = lighthouse.reservation_labels(hotel_id, stay["reservation"], date.fromisoformat(stay["arrival"]),
                                                  date.fromisoformat(stay["departure"]), lh)
            room = next((x for x in board["rooms"] if x["accommodation_id"].lower() == stay["id"].lower()), None)
            label_id = board["names"].get(e["label"])
            if room is None or not label_id:
                store.set_mirror(hotel_id, e["id"], "error", "kamer of label niet gevonden in Lighthouse")
                result["errors"] += 1
                continue
            ids = list(room["labels"])
            on = e.get("on") in (True, "true", 1)
            new = list(dict.fromkeys([*ids, label_id])) if on else [x for x in ids if x != label_id]
            if new != ids:
                lighthouse.set_labels(hotel_id, stay["reservation"], room["accommodation_id"], new, lh)
            store.set_mirror(hotel_id, e["id"], "done", "in Lighthouse gezet" if on else "in Lighthouse weggehaald")
            result["done"] += 1
            notes.append(f"{e['label']} {'aan' if on else 'uit'} kamer {stay.get('room') or '?'}")
        except Exception as exc:  # noqa: BLE001 - volgende wijziging; deze probeert de volgende run opnieuw
            logging.exception("%s: label niet naar Lighthouse", hotel_id)
            store.set_mirror(hotel_id, e["id"], "pending", f"fout, volgende run opnieuw: {exc}")
            result["errors"] += 1
    note = (f"{result['done']} wijziging(en) naar Lighthouse" + (f": {'; '.join(notes)}" if notes else "")
            + (f", {result['local']} alleen bij ons" if result["local"] else "")
            + (f", {result['errors']} fout(en)" if result["errors"] else ""))
    guests.log_robot_run(hotel_id, TASK, started, not result["errors"], len(todo), result["done"], note)
    return result


_NO_UNIT = "00000000-0000-0000-0000-000000000000"


def _move(hotel_id: str, e: dict, stay: dict, lighthouse, lh) -> str:
    """Verplaatsing naar een andere kamer (zelfde periode). Geeft de notitie; begint met "fout" als het niet kan."""
    src = (stay.get("unit") or "").lower()
    if src == (e.get("to_unit") or "").lower():
        return "stond al in die kamer in Lighthouse"
    if src != (e.get("from_unit") or "").lower():
        return "fout: in Lighthouse intussen in een andere kamer gezet, niet verplaatst"
    lighthouse.move_accommodation(hotel_id, stay["reservation"], stay["id"], e.get("from_unit") or _NO_UNIT,
                                  e["to_unit"], date.fromisoformat(stay["arrival"]),
                                  date.fromisoformat(stay["departure"]), lh)
    return "in Lighthouse naar de andere kamer gezet"


def _dates(hotel_id: str, e: dict, stay: dict, lighthouse, lh) -> str:
    """Andere datums in dezelfde kamer. Geeft de notitie; begint met "fout" als het niet kan."""
    now = (stay.get("arrival"), stay.get("departure"))
    if now == (e.get("to_arrival"), e.get("to_departure")):
        return "stond al op die datums in Lighthouse"
    if now != (e.get("from_arrival"), e.get("from_departure")):
        return "fout: in Lighthouse intussen andere datums, niet gewijzigd"
    unit = stay.get("unit") or ""
    if not unit:
        return "fout: nog niet geplaatst in Lighthouse, plaats de reservatie eerst in een kamer"
    lighthouse.move_accommodation(hotel_id, stay["reservation"], stay["id"], unit, unit,
                                  date.fromisoformat(stay["arrival"]), date.fromisoformat(stay["departure"]), lh,
                                  new_arrival=date.fromisoformat(e["to_arrival"]),
                                  new_departure=date.fromisoformat(e["to_departure"]))
    return "in Lighthouse op de nieuwe datums gezet"
