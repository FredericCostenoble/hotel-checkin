"""Monitor: het planbord van de eigen Reservation Manager.

Kamers en verblijven komen uit rm/store.py (overgenomen uit Lighthouse door processes/planboard_sync.py); naam,
kanaal, status en betaling van de gast uit de reservatie (tabel Reservations), als die er is.

Wijzigen (edit): labels aan of uit, naar een andere kamer (zelfde periode, verslepen), andere datums (alleen in het
venster van het verblijf, nooit door verslepen), een periode buiten dienst zetten of weghalen. Alles wordt eerst bij ons bewaard
(rm/store.py PlanboardEdits); de labels gaan bij de volgende robotrun ook naar Lighthouse als [naar_lighthouse]
labels aan staat (processes/planboard_mirror.py). Buiten dienst moet het hotel voorlopig zelf in Lighthouse zetten.
"""

from __future__ import annotations

from datetime import date, timedelta

from hotel_checkin.guests import repository as guests
from hotel_checkin.processes import planboard_mirror, planboard_sync
from hotel_checkin.rm import store

MAX_DAYS = 92


def view(hotel_id: str, start: str = "", days: int = 21) -> dict:
    from hotel_checkin.core import clock

    first = date.fromisoformat(start) if start else clock.today(hotel_id) - timedelta(days=1)
    days = max(1, min(int(days or 21), MAX_DAYS))
    end = first + timedelta(days=days)
    rooms = store.list_rooms(hotel_id)
    res = {r.reservation_id.lower(): r for r in guests.list_reservations(hotel_id)}
    edits = store.list_edits(hotel_id)
    # Alle verblijven met hun kamer en datums zoals wij ze kennen, dan pas filteren op het venster
    stays = [store.effective(s, edits) | {"source_unit": s["unit"], "source_arrival": s["arrival"],
                                          "source_departure": s["departure"]} for s in store.list_stays(hotel_id)]
    stays = sorted((s for s in stays if s["departure"] > first.isoformat() and s["arrival"] < end.isoformat()),
                   key=lambda s: (s["arrival"], s["room"] or ""))
    cm = {b["number"]: b for b in store.list_channel_bookings(hotel_id)} if any(
        s.get("source") == "channel_manager" for s in stays) else {}
    out = []
    for s in stays:
        r = res.get((s.get("reservation") or "").lower())
        item = {k: s[k] for k in ("id", "kind", "reservation", "unit", "room", "arrival", "departure", "persons",
                                  "guest_name")}
        item["labels"] = s["labels"]
        item["moved_from"] = s["source_unit"] if s["unit"] != s["source_unit"] else ""
        item["dates_changed"] = (s["arrival"], s["departure"]) != (s["source_arrival"], s["source_departure"])
        item["own"] = s.get("source") == "monitor"  # eigen periode buiten dienst: weg te halen in de monitor
        mine = [e for e in edits if e.get("stay") == s["id"] and e.get("kind") in ("label", "move", "dates")]
        item["edits"] = [{k: e.get(k) for k in ("kind", "label", "on", "from_room", "to_room", "from_arrival",
                                                "from_departure", "to_arrival", "to_departure", "at", "by", "mirror",
                                                "mirror_note")} for e in mine[-5:]]
        if s.get("source") == "channel_manager":
            item.update(_cm_info(s, cm))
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
            "synced_until": sync.get("end"), "interval": planboard_sync.interval_minutes(hotel_id),
            "labels": sorted(set(planboard_sync.known_labels(hotel_id)) | {x for s in out for x in s["labels"]}),
            "to_lighthouse": planboard_mirror.enabled(hotel_id)}


def edit(hotel_id: str, body: dict, user: str) -> dict:
    """Een wijziging op het planbord. body: {"action": "label", "stay", "label", "on"} of
    {"action": "ooo", "unit", "start", "end", "note"} (end = laatste dag buiten dienst) of
    {"action": "ooo_remove", "id"}. Geeft {"ok", "message", "mirror"}; ValueError bij foute invoer."""
    action = body.get("action")
    if action == "label":
        stay = store.get_stay(hotel_id, str(body.get("stay") or ""))
        label = str(body.get("label") or "").strip()
        if not stay or stay["kind"] != "stay" or not label:
            raise ValueError("verblijf of label")
        if label not in set(planboard_sync.known_labels(hotel_id)) | set(stay["labels"]):
            raise ValueError("onbekend label")
        on = bool(body.get("on"))
        if (label in store.effective_labels(stay, store.list_edits(hotel_id))) == on:
            return {"ok": True, "message": "niets te wijzigen", "mirror": ""}
        mirror = planboard_mirror.initial_state(hotel_id, "label")
        store.add_edit(hotel_id, {"kind": "label", "stay": stay["id"], "reservation": stay["reservation"],
                                  "label": label, "on": on, "by": user, "mirror": mirror})
        msg = ("bewaard; gaat bij de volgende run van de robot ook naar Lighthouse" if mirror == "pending"
               else "bewaard, alleen bij ons (Naar Lighthouse: labels staat uit)")
        return {"ok": True, "message": msg, "mirror": mirror}
    if action == "dates":
        return _dates(hotel_id, str(body.get("stay") or ""), str(body.get("arrival") or ""),
                      str(body.get("departure") or ""), user)
    if action == "move":
        return _move(hotel_id, str(body.get("stay") or ""), str(body.get("unit") or ""), user)
    if action == "ooo":
        start, last = date.fromisoformat(str(body.get("start"))), date.fromisoformat(str(body.get("end")))
        if last < start or (last - start).days > 366:
            raise ValueError("periode")
        unit = str(body.get("unit") or "")
        room = next((r for r in store.list_rooms(hotel_id) if r["unit"] == unit), None)
        if room is None:
            raise ValueError("kamer")
        block = store.add_block(hotel_id, unit, room.get("room", ""), start.isoformat(),
                                (last + timedelta(days=1)).isoformat(), str(body.get("note") or "")[:100])
        store.add_edit(hotel_id, {"kind": "out_of_order", "stay": block["id"], "unit": unit, "start": start.isoformat(),
                                  "end": last.isoformat(), "by": user, "mirror": "manual"})
        return {"ok": True, "mirror": "manual",
                "message": "bewaard; zet deze periode voorlopig ook zelf in Lighthouse (buiten dienst)"}
    if action == "ooo_remove":
        bid = str(body.get("id") or "")
        block = store.get_stay(hotel_id, bid)
        if not block or not store.remove_block(hotel_id, bid):
            raise ValueError("geen eigen periode buiten dienst")
        store.add_edit(hotel_id, {"kind": "out_of_order_remove", "stay": bid, "unit": block["unit"],
                                  "start": block["arrival"], "end": block["departure"], "by": user, "mirror": "manual"})
        return {"ok": True, "mirror": "manual", "message": "weggehaald; haal ze ook zelf weg in Lighthouse als ze daar staat"}
    raise ValueError("actie")



def _cm_booking(stay: dict) -> tuple[str, int]:
    """Nummer in de Channel Manager en volgnummer van de kamer, uit de id cm-<nummer>-<kamer>."""
    _, number, index = stay["id"].split("-", 2)
    return number, int(index)


def _cm_info(stay: dict, bookings: dict) -> dict:
    """Wat de monitor toont bij een boeking die alleen in de Channel Manager staat."""
    number, index = _cm_booking(stay)
    b = bookings.get(number) or {}
    rooms = b.get("rooms") or []
    room = rooms[index - 1] if 0 < index <= len(rooms) else {}
    return {"cm_only": True, "cm_number": number, "guest": stay.get("guest_name") or "", "source": b.get("channel") or "",
            "booking_number": b.get("channel_reference") or number, "rate_plan": room.get("rate_plan") or "",
            "room_type": room.get("room_type") or "", "status": b.get("status") or "", "open_amount": None,
            "paid": None, "total": b.get("total"), "virtual_card": b.get("virtual_card")}


def _norm_type(text: str) -> str:
    return " ".join("".join(c for c in (text or "").upper() if c.isalnum() or c == " ").split())


def _move(hotel_id: str, stay_id: str, unit: str, user: str) -> dict:
    """Een verblijf naar een andere kamer, voor exact dezelfde periode (de datums wijzigen kan alleen in het detail,
    nooit door te verslepen). De nieuwe kamer moet die hele periode vrij zijn (ook niet buiten dienst)."""
    stay = store.get_stay(hotel_id, stay_id)
    if not stay or stay["kind"] != "stay":
        raise ValueError("verblijf")
    rooms = {r["unit"]: r for r in store.list_rooms(hotel_id)}
    if unit not in rooms:
        raise ValueError("kamer")
    edits = store.list_edits(hotel_id)
    current = store.effective_unit(stay, edits)
    if unit == current:
        return {"ok": True, "message": "staat al in die kamer", "mirror": ""}
    arrival, departure = store.effective_dates(stay, edits)
    if store.occupied(hotel_id, unit, arrival, departure, stay["id"], edits):
        raise ValueError("kamer niet vrij in die periode")
    cm_only = stay.get("source") == "channel_manager"
    # Uit de Channel Manager: nog niet in de Reservation Manager, dus alleen bij ons (plaatsen)
    mirror = "local" if cm_only else planboard_mirror.initial_state(hotel_id, "move")
    warning = ""
    if cm_only:
        number, index = _cm_booking(stay)
        b = store.get_channel_booking(hotel_id, number) or {}
        rooms_b = b.get("rooms") or []
        want = (rooms_b[index - 1] if 0 < index <= len(rooms_b) else {}).get("room_type") or ""
        if want and _norm_type(want) not in _norm_type(rooms[unit].get("name", "")) \
                and _norm_type(rooms[unit].get("name", "")) not in _norm_type(want):
            warning = f" Let op: geboekt als {want}, geplaatst in {rooms[unit].get('name', '')}."
    store.add_edit(hotel_id, {"kind": "move", "stay": stay["id"], "reservation": stay["reservation"],
                              "from_unit": current, "to_unit": unit,
                              "from_room": (rooms.get(current) or {}).get("room", ""),
                              "to_room": rooms[unit].get("room", ""), "by": user, "mirror": mirror})
    msg = ("geplaatst, alleen bij ons (de boeking staat nog niet in de Reservation Manager)" if cm_only else
           "bewaard; gaat bij de volgende run van de robot ook naar Lighthouse" if mirror == "pending"
           else "bewaard, alleen bij ons (Naar Lighthouse: andere kamer staat uit)")
    return {"ok": True, "message": msg + warning, "mirror": mirror, "warning": warning.strip()}


MAX_NIGHTS = 60


def _dates(hotel_id: str, stay_id: str, arrival: str, departure: str, user: str) -> dict:
    """Andere aankomst en vertrek voor een verblijf, in dezelfde kamer. De kamer moet de nieuwe periode vrij zijn.
    Naar Lighthouse met [naar_lighthouse] datums; de beschikbaarheid naar de Channel Manager met
    [naar_channel_manager] beschikbaarheid (zolang Lighthouse Reservation Manager draait, stuurt die ze zelf door)."""
    from hotel_checkin.core import pms_copy

    stay = store.get_stay(hotel_id, stay_id)
    if not stay or stay["kind"] != "stay":
        raise ValueError("verblijf")
    a, d = date.fromisoformat(arrival), date.fromisoformat(departure)
    if d <= a or (d - a).days > MAX_NIGHTS:
        raise ValueError("periode")
    edits = store.list_edits(hotel_id)
    cur = store.effective(stay, edits)
    if (cur["arrival"], cur["departure"]) == (a.isoformat(), d.isoformat()):
        return {"ok": True, "message": "zelfde datums: niets te wijzigen", "mirror": ""}
    if cur["unit"] and store.occupied(hotel_id, cur["unit"], a.isoformat(), d.isoformat(), stay["id"], edits):
        raise ValueError("kamer niet vrij in de nieuwe periode")
    mirror = "local" if stay.get("source") == "channel_manager" else planboard_mirror.initial_state(hotel_id, "dates")
    cm = "pending" if pms_copy.cm_allowed(hotel_id, "beschikbaarheid") else "off"
    store.add_edit(hotel_id, {"kind": "dates", "stay": stay["id"], "reservation": stay["reservation"],
                              "unit": cur["unit"], "from_arrival": cur["arrival"], "from_departure": cur["departure"],
                              "to_arrival": a.isoformat(), "to_departure": d.isoformat(), "by": user,
                              "mirror": mirror, "cm": cm})
    msg = ("bewaard; gaat bij de volgende run van de robot ook naar Lighthouse" if mirror == "pending"
           else "bewaard, alleen bij ons (Naar Lighthouse: datums staat uit)")
    return {"ok": True, "message": msg, "mirror": mirror}
