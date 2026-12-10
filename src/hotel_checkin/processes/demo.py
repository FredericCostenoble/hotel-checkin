"""Testpagina met mock-reservaties (alleen buiten PRD): de hele flow van een gast tonen, stap voor stap.

Op de testpagina (monitor, demo.html) maak je een mock-reservatie: kanaal (website, Booking.com, Expedia), datums,
kamer, naam, e-mailadres en gsm-nummer. Per mock-reservatie een tijdlijn met alle automatische stappen, altijd in
volgorde. Zoals bij een echte reservatie voert de robot (timer van de berichten, elke 2 minuten: run_due) elke stap
zelf uit zodra het geplande tijdstip bereikt is. Met de knop voer je de volgende stap meteen uit (sneller gaan); de
gesimuleerde klok schuift dan mee naar het moment van die stap (bv. 2 dagen voor aankomst), ook in de gast-app.
Per stap bewaren we wanneer ze werkelijk uitgevoerd werd en door wie (de robot of de knop).

Teksten: de tijdlijn bevat codes met parameters ({"k": ..., "p": {...}}); de testpagina vertaalt ze in de taal van
de gebruiker (NL/EN). Berichten aan de gast blijven in de taal van de gast.

Veiligheid:
- Bestaat niet in PRD (available(); repository weigert mock-reservaties in PRD).
- Mock-reservaties staan in een eigen tabel (MockReservations, id mock-...): de Lighthouse-robot, de lijsten en het
  dagelijkse overzicht zien ze niet, en er wordt niets in Lighthouse gelezen of geschreven. De reservatielijst van de
  monitor toont ze wel (badge TEST), en de timer van de berichten volgt ze op (run_due).
- De berichten gaan wel naar het ingegeven adres en nummer (core/safety.py, direct_delivery), met [DEMO] in het
  onderwerp van de mail.
- Salto: nog niet gekoppeld (gegevens volgende week). De pincode is een voorbeeld (DEMO); zodra Salto er is, kan deze
  stap de Salto-testomgeving gebruiken.
- Betalen: een demo-betaalpagina (/api/demo/pay/<token>) in plaats van de betaallink van Lighthouse.
"""

from __future__ import annotations

import json
import os
import secrets as _secrets
from datetime import UTC, date, datetime, time, timedelta

from hotel_checkin.core import clock, workflow
from hotel_checkin.core.models import Guest, Reservation, normalize_language
from hotel_checkin.core.safety import direct_delivery, is_production
from hotel_checkin.guests import repository as repo

SOURCES = {"website": "Booking Engine (website)", "booking": "Booking.com", "expedia": "Expedia"}
PAY_STATES = ("paid", "room_paid", "unpaid", "invoice")  # invoice: betaalt op factuur achteraf (gastprofiel)

# De automatische stappen, in volgorde. kind: message = bericht uit de workflow, other = eigen afhandeling.
STEPS = (
    ("booked", "Reservatie binnengekomen"),
    ("confirmation", "Bevestigingsmail met link naar het check-in-formulier"),
    ("reminder", "Herinnering: check-in-formulier invullen"),
    ("pay_request", "Betaalverzoek: betaallink voor wat nog openstaat"),
    ("salto_pin", "Pincode aanmaken bij Salto"),
    ("pms_sync", "Pincode in Lighthouse, kamer klaar om in te checken"),
    ("access_code", "Code-mail en WhatsApp: pincode en praktische info"),
    ("arrival", "Aankomst en verblijf"),
    ("departure", "Vertrek"),
    ("thank_you", "Bedankmail na het verblijf"),
)
MESSAGE_STEPS = ("confirmation", "reminder", "access_code", "thank_you")
STEP_KEYS = tuple(k for k, _ in STEPS)

ROBOT = "robot"  # wie een stap uitvoerde als het de timer was (anders de gebruiker die op de knop drukte)


class DemoError(Exception):
    """Fout voor de testpagina: code + parameters (vertaald op de testpagina), Nederlandse tekst als terugval."""

    def __init__(self, code: str, text: str, **p: object) -> None:
        super().__init__(text)
        self.code, self.p = code, p


def _ev(k: str, **p: object) -> dict:
    """Gebeurtenis op de tijdlijn: code + parameters (vertaald op de testpagina)."""
    return {"k": k, "p": p}


def available() -> bool:
    return not is_production()


def _guard() -> None:
    if not available():
        raise DemoError("not_prd", "De testpagina bestaat niet in PRD")


# ---------------------------------------------------------------- toestand per mock-reservatie


def _state_pk(hotel_id: str) -> str:
    return f"mock~{hotel_id}"


def load_state(hotel_id: str, reservation_id: str) -> dict:
    raw = repo.get_state(_state_pk(hotel_id), reservation_id)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def _save_state(hotel_id: str, reservation_id: str, state: dict) -> None:
    repo.set_state(_state_pk(hotel_id), reservation_id, json.dumps(state))


def sim_now(r: Reservation) -> datetime:
    """Gesimuleerde tijd van deze mock-reservatie (de tijd van de laatst uitgevoerde stap), anders nu."""
    st = load_state(r.hotel_id, r.reservation_id)
    now = datetime.now(clock.tz(r.hotel_id))
    if st.get("sim_now"):
        return max(datetime.fromisoformat(st["sim_now"]).astimezone(clock.tz(r.hotel_id)), now)
    return now


def _at(hotel_id: str, day: date, hhmm: str) -> datetime:
    h, m = (int(x) for x in (hhmm or "10:00").split(":")[:2])
    return datetime.combine(day, time(h, m), tzinfo=clock.tz(hotel_id))


# ---------------------------------------------------------------- aanmaken


def rooms(hotel_id: str) -> list[str]:
    from hotel_checkin.core.hotels import load_hotel

    order = load_hotel(hotel_id).get("kamers", {}).get("lijst_volgorde") or []
    return [str(x) for x in order if str(x).strip() and str(x) != "-"]


def options(hotel_id: str) -> dict:
    """Keuzes voor het formulier op de testpagina."""
    today = clock.today(hotel_id)
    return {"available": available(), "rooms": rooms(hotel_id), "sources": SOURCES,
            "languages": ["nl", "fr", "en", "de", "es"],
            "default_arrival": (today + timedelta(days=10)).isoformat(),
            "default_departure": (today + timedelta(days=12)).isoformat(),
            "steps": [{"key": k, "title": t} for k, t in STEPS]}


def create(hotel_id: str, data: dict, user: str) -> dict:
    """Mock-reservatie maken. Niets in Lighthouse; de reservatie bestaat alleen op de testpagina."""
    _guard()
    from hotel_checkin.checkin.service import EMAIL_RE, normalize_phone

    kind = str(data.get("source") or "website")
    if kind not in SOURCES:
        raise DemoError("bad_source", "Kies website, Booking.com of Expedia")
    first, last = str(data.get("first_name") or "").strip(), str(data.get("last_name") or "").strip()
    if not last:
        raise DemoError("no_name", "Geef een naam in")
    try:
        arrival = date.fromisoformat(str(data.get("arrival")))
        departure = date.fromisoformat(str(data.get("departure")))
    except ValueError as exc:
        raise DemoError("bad_date", "Ongeldige datum") from exc
    if departure <= arrival:
        raise DemoError("dep_before_arr", "Vertrek moet na aankomst liggen")
    email = str(data.get("email") or "").strip().lower()
    if email and not EMAIL_RE.match(email):
        raise DemoError("bad_email", "Ongeldig e-mailadres")
    phone = None
    if str(data.get("phone") or "").strip():
        phone = normalize_phone(str(data["phone"]))
        if not phone:
            raise DemoError("bad_phone", "Ongeldig gsm-nummer (met landcode, bv. +32...)")
    if not email and not phone:
        raise DemoError("need_contact", "Geef minstens een e-mailadres of gsm-nummer in")
    room = str(data.get("room") or "").strip() or (rooms(hotel_id) or ["16"])[0]
    persons = max(1, min(int(data.get("persons") or 2), 8))
    price = max(0.0, float(data.get("price") or 120))
    pay_state = str(data.get("pay_state") or "room_paid")
    if pay_state not in PAY_STATES:
        pay_state = "room_paid"
    nights = (departure - arrival).days
    cfg = workflow.config(hotel_id)
    p = cfg["parameters"]
    tax = round(p["city_tax_amount"] * persons * (nights if p["city_tax_unit"] == "person_night" else 1), 2)
    room_total = round(price * nights, 2)
    folio = [{"label": "Logies", "qty": nights, "amount": room_total},
             {"label": "Citytax", "qty": persons * nights, "amount": tax}]
    total = round(room_total + tax, 2)
    open_amount = {"paid": 0.0, "room_paid": tax, "unpaid": total, "invoice": total}[pay_state]
    rid = repo.MOCK_PREFIX + _secrets.token_hex(6)
    r = Reservation(
        hotel_id=hotel_id, reservation_id=rid,
        guest=Guest(first_name=first, last_name=last, email=email or None, phone=phone,
                    language=normalize_language(str(data.get("language") or "nl")),
                    # Zoals in het echt: toestemming voor WhatsApp en sms pas als de gast zijn gsm-nummer invult in het
                    # check-in-formulier (dan zet checkin/service.py phone_consent); tot dan alleen mail
                    phone_consent=None),
        arrival=arrival, departure=departure, rooms=[room],
        room_names={room: str(data.get("room_type") or "Double room")},
        source=SOURCES[kind], paid=pay_state == "paid", open_amount=open_amount, folio=folio, folio_total=total,
        room_type=str(data.get("room_type") or "Double room"),
        rate_plan="NRF" if data.get("nfr") else "STANDARD RATE", non_refundable=bool(data.get("nfr")),
        booking_number=f"DEMO-{_secrets.randbelow(900000) + 100000}", pms_status="Bevestigd",
        guest_count=persons, booked_at=datetime.now(UTC), invoice_later=pay_state == "invoice",
    )
    repo.save_reservation(r)
    now = datetime.now(clock.tz(hotel_id))
    setup = {k: data.get(k) for k in ("source", "first_name", "last_name", "arrival", "departure", "email", "phone",
                                      "language", "room", "room_type", "persons", "price", "pay_state", "nfr",
                                      )}
    _save_state(hotel_id, rid, {
        "setup": setup, "by": user, "sim_now": now.isoformat(),
        "steps": {"booked": {"status": "done", "at": now.isoformat(), "real_at": now.isoformat(), "by": user,
                             "events": [_ev("booked", booking=r.booking_number, source=SOURCES[kind])]}},
        "guest": [],
    })
    return view(hotel_id, repo.get_reservation(hotel_id, rid))


def restart(hotel_id: str, reservation_id: str, user: str) -> dict:
    """Opnieuw beginnen: dezelfde gegevens, een nieuwe mock-reservatie (nieuwe link), de oude weg."""
    _guard()
    st = load_state(hotel_id, reservation_id)
    if not st.get("setup"):
        raise DemoError("not_found", "Testreservatie niet gevonden")
    out = create(hotel_id, st["setup"], user)
    delete(hotel_id, reservation_id)
    return out


def delete(hotel_id: str, reservation_id: str) -> None:
    """Mock-reservatie volledig weg: de reservatie, haar berichtenlog, de ingevulde formulieren, de link (token) en de
    tijdlijn. Er bestaat geen gastprofiel of opt-out voor mock-reservaties (checkin/service.py), dus verder niets.
    Echte reservaties kunnen hier nooit weg (alleen ids mock-...)."""
    _guard()
    if not repo.is_mock(reservation_id):
        raise DemoError("only_mock", "Alleen mock-reservaties")
    repo.delete_reservation(hotel_id, reservation_id)
    repo.delete_state(_state_pk(hotel_id), reservation_id)


def delete_all(hotel_id: str) -> int:
    """Alle mock-reservaties van dit hotel weg (testpagina proper maken). Geeft het aantal terug."""
    _guard()
    mocks = repo.list_mock_reservations(hotel_id)
    for r in mocks:
        delete(hotel_id, r.reservation_id)
    return len(mocks)


# ---------------------------------------------------------------- tijdlijn


def _workflow_step(hotel_id: str, r: Reservation, name: str, cfg: dict) -> workflow.Step | None:
    return next((s for s in workflow.steps_for(hotel_id, r, cfg) if s.step == name), None)


def planned(hotel_id: str, r: Reservation, cfg: dict | None = None) -> dict[str, datetime]:
    """Wanneer elke stap in het echt zou gebeuren (in volgorde; een late boeking schuift alles op)."""
    from hotel_checkin.core.hotels import load_hotel
    from hotel_checkin.processes import grant_access

    cfg = cfg or workflow.config(hotel_id)
    st = load_state(hotel_id, r.reservation_id)
    booked = st.get("steps", {}).get("booked", {}).get("at")
    start = datetime.fromisoformat(booked) if booked else datetime.now(clock.tz(hotel_id))

    def before(name: str, default: int) -> int:
        s = _workflow_step(hotel_id, r, name, cfg)
        return s.days if s and s.when == "days_before_arrival" else default

    code_days = before("access_code", 2)
    pay_days = int(load_hotel(hotel_id).get("betaalverzoek", {}).get("dagen_vooraf", code_days) or code_days)
    ty = _workflow_step(hotel_id, r, "thank_you", cfg)
    out = {
        "booked": start,
        "confirmation": start + timedelta(minutes=2),
        "reminder": _at(hotel_id, r.arrival - timedelta(days=before("reminder", 7)), "10:00"),
        "pay_request": _at(hotel_id, r.arrival - timedelta(days=pay_days), "09:00"),
        "salto_pin": _at(hotel_id, r.arrival - timedelta(days=code_days), "10:00"),
        "pms_sync": _at(hotel_id, r.arrival - timedelta(days=code_days), "10:01"),
        "access_code": _at(hotel_id, r.arrival - timedelta(days=code_days), "10:02"),
        "arrival": grant_access.period(hotel_id, r)[0],
        "departure": grant_access.checkout_at(hotel_id, r),
        "thank_you": _at(hotel_id, r.departure + timedelta(days=ty.days if ty else 1), "10:00"),
    }
    last = None
    for k in STEP_KEYS:  # altijd chronologisch: niets vroeger dan de stap ervoor
        if last is not None and out[k] < last:
            out[k] = last + timedelta(minutes=1)
        last = out[k]
    return out


def next_step(state: dict) -> str | None:
    done = state.get("steps", {})
    return next((k for k in STEP_KEYS if k not in done), None)


def view(hotel_id: str, r: Reservation | None) -> dict:
    """Alles voor de testpagina over één mock-reservatie: gegevens, gesimuleerde tijd, tijdlijn en berichten."""
    if r is None:
        raise DemoError("not_found", "Testreservatie niet gevonden")
    from hotel_checkin.messaging import templates
    from hotel_checkin.processes.send_messages import money

    cfg = workflow.config(hotel_id)
    st = load_state(hotel_id, r.reservation_id)
    when = planned(hotel_id, r, cfg)
    nxt = next_step(st)
    msgs = repo.messages_for(hotel_id, r.reservation_id)
    # Berichten bij de stap die ze verstuurde (ook het info-bericht na het eerste WhatsApp of sms)
    owner = {row: k for k, v in st.get("steps", {}).items() for row in v.get("messages", [])}

    def step_of(m: dict) -> str:
        return owner.get(m["RowKey"]) or m["message_type"]
    steps = []
    for key, title in STEPS:
        done = st.get("steps", {}).get(key)
        sent = [{"channel": m["channel"], "to": m.get("recipient", ""), "ok": bool(m["ok"]), "status": m.get("status", ""),
                 "error": m.get("error", ""), "at": m.get("sent_at", ""), "room": m.get("room", ""),
                 "type": m["message_type"]}
                for m in msgs if step_of(m) == key]
        steps.append({"key": key, "title": title, "planned": when[key].isoformat(),
                      "state": done["status"] if done else ("next" if key == nxt else "waiting"),
                      "at": (done or {}).get("at", ""), "real_at": (done or {}).get("real_at", ""),
                      "by": (done or {}).get("by", ""),
                      "events": (done or {}).get("events", []), "messages": sent,
                      "info": _info(hotel_id, r, key, cfg)})
    lang = normalize_language(r.guest.language)
    return {
        "id": r.reservation_id, "booking_number": r.booking_number, "source": r.source,
        "flow": workflow.flow_for(hotel_id, r, cfg), "rate": workflow.rate_of(r),
        "first_name": r.guest.first_name, "last_name": r.guest.last_name, "email": r.guest.email or "",
        "phone": r.guest.phone or "", "language": lang, "arrival": r.arrival.isoformat(),
        "departure": r.departure.isoformat(), "rooms": r.rooms, "room_type": r.room_type, "persons": r.guest_count,
        "paid": r.paid, "room_paid": workflow.room_paid(r), "invoice_later": r.invoice_later,
        "open_amount": money(r.open_amount or 0.0), "total": money(r.folio_total or 0.0),
        "form_completed": r.checkin_completed_at.isoformat() if r.checkin_completed_at else "",
        "phone_consent": bool(r.guest.phone_consent),
        "pins": [c.get("pin") for c in r.access_codes],
        "app_link": templates.checkin_link(hotel_id, r.token or "", lang),
        "pay_link": pay_url(r) if r.token else "",
        "sim_now": st.get("sim_now", ""), "next": nxt, "steps": steps, "guest": st.get("guest", []),
        "created_by": st.get("by", ""), "created_at": st.get("steps", {}).get("booked", {}).get("real_at", ""),
        "blocked": st.get("blocked") or None, "robot_due": bool(nxt and when[nxt] <= datetime.now(clock.tz(hotel_id))),
    }


def _info(hotel_id: str, r: Reservation, key: str, cfg: dict) -> dict:
    """Korte uitleg bij een stap (wat er in het echt gebeurt), als code + parameters."""
    if key in MESSAGE_STEPS:
        s = _workflow_step(hotel_id, r, key, cfg)
        if s is None or not s.enabled:
            return _ev("msg_off")
        return _ev("msg_via", channels=list(s.channels), conds=[c for c in s.only_if if c != "not_cancelled"])
    return _ev("info_" + key)


def list_view(hotel_id: str) -> list[dict]:
    _guard()
    return [view(hotel_id, r) for r in repo.list_mock_reservations(hotel_id)]


# ---------------------------------------------------------------- uitvoeren


def run_step(hotel_id: str, reservation_id: str, key: str, user: str) -> dict:
    """Voer de volgende stap uit (alleen de volgende: altijd in volgorde). De gesimuleerde klok schuift naar het
    moment van die stap. Geeft de bijgewerkte view terug; DemoError als het (nog) niet kan."""
    _guard()
    r = repo.get_reservation(hotel_id, reservation_id) if repo.is_mock(reservation_id) else None
    if r is None:
        raise DemoError("not_found", "Testreservatie niet gevonden")
    st = load_state(hotel_id, reservation_id)
    nxt = next_step(st)
    if nxt is None:
        raise DemoError("all_done", "Alle stappen zijn al uitgevoerd")
    if key != nxt:
        raise DemoError("next_first", f"Eerst de volgende stap: {dict(STEPS)[nxt]}", step=nxt)
    started = datetime.now(clock.tz(hotel_id))
    run = st.get("running") or {}
    if run.get("at") and started - datetime.fromisoformat(run["at"]) < timedelta(minutes=3):
        # de robot en de knop tegelijk: nooit twee keer dezelfde stap (bv. twee keer dezelfde mail)
        raise DemoError("busy", "Deze stap wordt net uitgevoerd", step=run.get("step", key))
    cfg = workflow.config(hotel_id)
    moment = planned(hotel_id, r, cfg)[key]
    sim = datetime.fromisoformat(st["sim_now"]) if st.get("sim_now") else moment
    moment = max(moment, sim)
    # Gesimuleerde tijd eerst vooruit: de gast-app en de berichten zien dan het juiste moment
    prev_sim = st.get("sim_now")
    st["sim_now"] = moment.isoformat()
    st["running"] = {"step": key, "at": started.isoformat()}
    _save_state(hotel_id, reservation_id, st)
    before = {m["RowKey"] for m in repo.messages_for(hotel_id, reservation_id)}
    try:
        status, events = _HANDLERS[key](hotel_id, r, cfg, moment)
    except DemoError as exc:
        st = load_state(hotel_id, reservation_id)
        st.pop("running", None)
        st["sim_now"] = prev_sim or st.get("sim_now")  # stap niet gebeurd: klok niet vooruit
        st["blocked"] = {"step": key, "code": exc.code, "p": exc.p, "text": str(exc),
                         "at": started.isoformat(), "by": user}
        _save_state(hotel_id, reservation_id, st)
        raise
    new = [m["RowKey"] for m in repo.messages_for(hotel_id, reservation_id) if m["RowKey"] not in before]
    st = load_state(hotel_id, reservation_id)
    st.setdefault("steps", {})[key] = {"status": status, "at": moment.isoformat(),
                                        "real_at": datetime.now(clock.tz(hotel_id)).isoformat(), "by": user,
                                        "events": events, "messages": new}
    st["sim_now"] = moment.isoformat()
    st.pop("running", None)
    st.pop("blocked", None)
    _save_state(hotel_id, reservation_id, st)
    return view(hotel_id, repo.get_reservation(hotel_id, reservation_id))


def run_due(hotel_id: str) -> int:
    """Door de robot (timer van de berichten, elke 2 minuten): voer bij elke mock-reservatie de stappen uit waarvan
    het geplande tijdstip (in het echt) bereikt is, in volgorde. Zoals bij een echte reservatie; de knop op de
    testpagina dient alleen om sneller te gaan. Een stap die (nog) niet kan, bv. de pincode als de kamer niet betaald
    is, blijft staan (te zien op de testpagina) en wordt de volgende keer opnieuw geprobeerd. Geeft het aantal
    uitgevoerde stappen terug."""
    if not available():
        return 0
    done = 0
    for r in repo.list_mock_reservations(hotel_id):
        for _ in STEP_KEYS:
            st = load_state(hotel_id, r.reservation_id)
            nxt = next_step(st)
            if nxt is None:
                break
            fresh = repo.get_reservation(hotel_id, r.reservation_id)
            if fresh is None or planned(hotel_id, fresh)[nxt] > datetime.now(clock.tz(hotel_id)):
                break
            try:
                run_step(hotel_id, r.reservation_id, nxt, ROBOT)
                done += 1
            except DemoError:
                break  # staat in "blocked"; volgende keer opnieuw
    return done


def _message(name: str):
    def handler(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
        from hotel_checkin.processes import send_messages

        step = _workflow_step(hotel_id, r, name, cfg)
        if step is None or not step.enabled:
            return "skipped", [_ev("skipped_off")]
        failed = [c for c in step.only_if if not workflow.CONDITIONS[c](r)]
        if name == "access_code" and "room_paid" in failed:
            raise DemoError("unpaid_code", "De kamer is nog niet betaald: geen pincode en geen code-mail. "
                            "Laat de gast betalen via de betaalknop, of klik op Betaling simuleren.")
        if failed:
            return "skipped", [_ev("skipped_cond", conds=failed)]
        try:
            with direct_delivery():
                results = send_messages.deliver(hotel_id, step, r, cfg, note="testpagina (mock)")
        except Exception as exc:  # noqa: BLE001 - bv. een ontbrekende instelling van Twilio: tonen, stap niet afgevinkt
            raise DemoError("send_failed", f"Versturen mislukt: {type(exc).__name__}: {exc}",
                            detail=f"{type(exc).__name__}: {exc}") from exc
        # de berichten zelf (met de status van Twilio) toont de testpagina uit het berichtenlog
        events = [] if results else [_ev("nothing_sent")]
        if name in ("reminder", "access_code") and "whatsapp" in step.channels and not send_messages.recipients(r, "phone"):
            events.append(_ev("no_phone_consent"))
        return "done", events
    return handler


def _pay_request(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    from hotel_checkin.processes.send_messages import money

    if r.invoice_later:
        return "skipped", [_ev("skipped_invoice")]
    if r.paid is True or (r.open_amount or 0) <= 0.004:
        return "skipped", [_ev("skipped_nothing_open")]
    r.pay_link = pay_url(r)
    repo.save_reservation(r, fields=repo.PAY_LINK_FIELDS + repo.PAY_REQUEST_FIELDS)
    return "done", [_ev("pay_ready", amount=money(r.open_amount), what="tax" if workflow.room_paid(r) else "all")]


def _salto_pin(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    from hotel_checkin.processes import grant_access

    if not workflow.room_paid(r):
        raise DemoError("unpaid_pin", "De kamer is nog niet betaald: Salto maakt pas een code als de kamer betaald is "
                        "(de toeristenbelasting mag openstaan). Laat de gast betalen via de betaalknop, "
                        "of klik op Betaling simuleren.")
    length = grant_access.pin_length(hotel_id) or 4
    taken: set[str] = set()
    codes = []
    for room in r.rooms:
        pin = grant_access.new_pin(length, taken)
        taken.add(pin)
        codes.append({"room": room, "pin": pin, "user_id": None, "group_id": None, "schedule_id": None, "demo": True})
    start, end = grant_access.period(hotel_id, r)
    r.access_codes, r.access_valid_from, r.access_valid_until = codes, start, end
    repo.save_reservation(r, fields=repo.SALTO_FIELDS)
    return "done", [_ev("pin_granted", pin=c["pin"], room=c["room"], start=start.isoformat(), end=end.isoformat())
                    for c in codes] + [_ev("pin_demo")]


def _pms_sync(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    pins = [{"room": c["room"], "pin": c["pin"]} for c in r.access_codes]
    return "done", [_ev("pms_real", pins=pins), _ev("pms_mock")]


def _arrival(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    events = [_ev("arrival_in")]
    if not r.checkin_completed_at:
        events.append(_ev("arrival_no_form"))
    return "done", events


def _departure(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    from hotel_checkin.core.hotels import load_hotel
    from hotel_checkin.processes.send_messages import money

    co = load_hotel(hotel_id).get("checkout", {})
    events = [_ev("departure_co", until=co.get("tot", "11:00"), room_until=co.get("kamer_tot") or co.get("tot", "11:00"),
                  door_until=co.get("voordeur_tot", "23:59")),
              _ev("departure_cleanup")]
    if r.invoice_later:
        events.append(_ev("departure_invoice"))
    elif (r.open_amount or 0) > 0.004 and r.paid is not True:
        events.append(_ev("departure_open", amount=money(r.open_amount)))
    return "done", events


def _booked(hotel_id: str, r: Reservation, cfg: dict, moment: datetime) -> tuple[str, list[str]]:
    return "done", [_ev("created")]


_HANDLERS = {
    "booked": _booked, "confirmation": _message("confirmation"), "reminder": _message("reminder"),
    "pay_request": _pay_request, "salto_pin": _salto_pin, "pms_sync": _pms_sync,
    "access_code": _message("access_code"), "arrival": _arrival, "departure": _departure,
    "thank_you": _message("thank_you"),
}


# ---------------------------------------------------------------- API van de testpagina


def api(hotel_id: str, method: str, action: str, body: dict, user: str) -> tuple[int, dict]:
    """/api/monitor/<hotel>/demo (function_app.py en de devserver). GET: keuzes en mock-reservaties. POST ?action=
    create (body: gegevens), step (id, step), pay (id), restart (id), delete (id), delete_all."""
    if not available():
        return 404, {"error": "not_found"}
    rid = str((body or {}).get("id") or "")
    try:
        if method == "GET":
            return 200, {"options": options(hotel_id), "items": list_view(hotel_id)}
        if action == "create":
            return 200, create(hotel_id, body or {}, user)
        if action == "step":
            return 200, run_step(hotel_id, rid, str(body.get("step") or ""), user)
        if action == "pay":
            return 200, simulate_payment(hotel_id, rid, user, via="button")
        if action == "restart":
            return 200, restart(hotel_id, rid, user)
        if action == "delete":
            delete(hotel_id, rid)
            return 200, {"ok": True}
        if action == "delete_all":
            return 200, {"ok": True, "deleted": delete_all(hotel_id)}
        return 400, {"error": "action"}
    except DemoError as exc:
        return 400, {"error": str(exc), "code": exc.code, "p": exc.p}


# ---------------------------------------------------------------- acties van de gast (los van de tijdlijn)


def pay_url(r: Reservation) -> str:
    """Demo-betaalpagina (Function App) in plaats van de betaallink van Lighthouse."""
    host = os.environ.get("WEBSITE_HOSTNAME") or "localhost:7071"
    scheme = "http" if host.startswith("localhost") else "https"
    return f"{scheme}://{host}/api/demo/pay/{r.token}"


def simulate_payment(hotel_id: str, reservation_id: str, by: str, via: str = "page") -> dict:
    """De gast betaalt alles wat openstaat (via: page = demo-betaalpagina, button = knop op de testpagina)."""
    _guard()
    from hotel_checkin.processes.send_messages import money

    r = repo.get_reservation(hotel_id, reservation_id) if repo.is_mock(reservation_id) else None
    if r is None:
        raise DemoError("not_found", "Testreservatie niet gevonden")
    amount = r.open_amount or 0.0
    if amount <= 0.004 and r.paid:
        raise DemoError("nothing_open", "Er staat niets meer open")
    r.paid, r.open_amount = True, 0.0
    repo.save_reservation(r, fields=("paid", "open_amount"))
    st = load_state(hotel_id, reservation_id)
    st.pop("blocked", None)  # bv. de pincode wachtte op de betaling: de robot probeert opnieuw
    st.setdefault("guest", []).append({"at": st.get("sim_now") or datetime.now(clock.tz(hotel_id)).isoformat(),
                                       "real_at": datetime.now(clock.tz(hotel_id)).isoformat(),
                                       "k": "paid", "p": {"amount": money(amount), "via": via, "user": by}})
    _save_state(hotel_id, reservation_id, st)
    return view(hotel_id, repo.get_reservation(hotel_id, reservation_id))


def by_token(token: str) -> Reservation | None:
    if not available() or not token:
        return None
    r = repo.get_by_token(token)
    return r if r is not None and repo.is_mock(r.reservation_id) else None
