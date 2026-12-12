"""Bouwblok: Lighthouse Channel Manager (vroeger Cubilis) lezen, per hotel.

Waarom: de Reservation Manager van Lighthouse wordt op termijn vervangen door een eigen Reservation Manager; de
Channel Manager blijft. Dit blok is de laag tussen onze code en de Channel Manager. Het spreekt enkel met
Lighthouse (browserautomatisatie, robotgebruiker, zie channel_manager_browser.py) en neemt geen beslissingen.

Wat het blok aanbiedt (12/12/2026), alles alleen lezen:
- get_distribution: de koppeling kamertypes, tarieven en extra's tussen Reservation Manager en Channel Manager
  (Instellingen > Distributie in de Reservation Manager).
- get_reservations / list_reservations: de reservatielijst (nieuw, gewijzigd, geannuleerd) met kanaal, nummer bij
  het kanaal, data, personen en totaal. Via de JSON-API die de pagina Reserveringen zelf gebruikt.
- get_reservation: detail van één reservatie (printpagina): kamers met kamertype, tarief, personen, prijs per
  nacht, totaal, opmerkingen en betaalinfo (virtuele kaart).
- get_channels / room_types: kanalen met hun kamertypes en tarieven.
- get_calendar: per kamertype (en tarief) en dag de beschikbaarheid, prijs en restricties, over alle kanalen
  samen of voor één kanaal. Via de JSON-API van de pagina Kalender.
- set_availability: plaats voorzien voor schrijven (aantal vrije kamers per kamertype per dag), nog niet gebouwd.
De robotgebruiker moest eerst de algemene voorwaarden van de Channel Manager aanvaarden (gedaan door Frederic op
12/12/2026); zou dat opnieuw gevraagd worden, dan geeft elke functie ChannelManagerTermsRequired.

Hoe het nu samenhangt (verkenning 12/12/2026): de Channel Manager is PMS-gekoppeld. De Reservation Manager stuurt
beschikbaarheid, prijs, minimum/maximum verblijf, sluiten, inchecken/uitchecken en single use naar de Channel
Manager (knop Synchroniseren op Instellingen > Distributie); reservaties van de kanalen komen via de Channel Manager
in de Reservation Manager.

Testen (toont geen gastgegevens):
    python -m hotel_checkin.pms.channel_manager lucca --distribution
    python -m hotel_checkin.pms.channel_manager lucca --hours 24
    python -m hotel_checkin.pms.channel_manager lucca --detail <nummer>
    python -m hotel_checkin.pms.channel_manager lucca --calendar 14 [--channel <id>]
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from hotel_checkin.core.models import Guest
from hotel_checkin.pms.channel_manager_browser import (
    ChannelManagerSession,
    ChannelManagerTermsRequired,
)
from hotel_checkin.pms.channel_manager_parse import (
    TZ,
    ChannelInfo,
    Distribution,
    ReservationRow,
    parse_channel_availability,
    parse_channels,
    parse_distribution,
    parse_master_availability,
    parse_print,
    parse_reservation_rows,
)
from hotel_checkin.pms.lighthouse_parse import split_name

__all__ = [
    "CalendarDay",
    "ChannelInfo",
    "ChannelManagerSession",
    "ChannelManagerTermsRequired",
    "ChannelReservation",
    "Distribution",
    "connect",
    "get_calendar",
    "get_channels",
    "get_distribution",
    "get_reservation",
    "get_reservations",
    "list_reservations",
    "room_types",
    "set_availability",
]


@dataclass
class ChannelReservation:
    """Een reservatie zoals de Channel Manager ze van een kanaal (Booking.com, Expedia, eigen boekingsmodule) kreeg."""
    hotel_id: str
    number: str  # nummer in de Channel Manager (zelfde nummer als in de meldingsmails van Cubilis)
    status: str  # new, modified, cancelled
    channel: str | None = None  # Booking.com, Expedia, ...
    channel_reference: str | None = None  # nummer bij het kanaal
    booked_at: datetime | None = None
    arrival: date | None = None
    departure: date | None = None
    arrival_time: str | None = None
    guest: Guest | None = None  # naam; e-mail alleen uit get_reservation (meestal het doorstuuradres van het kanaal)
    rooms: list[ChannelRoom] = field(default_factory=list)  # alleen uit get_reservation
    guests: int | None = None  # aantal personen
    nights: int | None = None
    total: float | None = None
    currency: str | None = None
    virtual_card: bool | None = None  # betaling met een virtuele kaart van het kanaal (VCC)
    remarks: str | None = None  # opmerkingen en betaalinfo zoals het kanaal ze meegaf


@dataclass
class ChannelRoom:
    """Eén kamer van een kanaalreservatie."""
    room_type_id: str  # kamertype in de Channel Manager (zie Distribution.room_types, room_types); "" = niet gevonden
    room_type: str = ""  # naam van het kamertype
    rate_plan: str | None = None  # naam van het tarief, zoals het kanaal het doorgaf
    adults: int | None = None
    children: int | None = None
    babies: int | None = None
    price_per_night: dict[date, float] = field(default_factory=dict)
    total: float | None = None
    guest_name: str | None = None  # naam van de gast in deze kamer, als het kanaal die meegaf


@dataclass
class CalendarDay:
    """Wat de Channel Manager op één dag toont voor een kamertype (en tarief)."""
    day: date
    room_type_id: str
    rate_plan_id: str | None = None  # None: geldt voor het kamertype (bv. beschikbaarheid)
    channel_id: str | None = None  # None: over alle kanalen samen
    available: int | None = None
    price: float | None = None
    single_use_price: float | None = None
    min_stay: int | None = None
    min_stay_arrival: int | None = None
    max_stay: int | None = None
    max_stay_arrival: int | None = None
    closed: bool | None = None
    closed_to_arrival: bool | None = None
    closed_to_departure: bool | None = None


def connect(hotel_id: str) -> ChannelManagerSession:
    """Eén aangemelde sessie voor meerdere oproepen na elkaar:

        with channel_manager.connect("lucca") as cm:
            mapping = channel_manager.get_distribution("lucca", cm)
    """
    return ChannelManagerSession(hotel_id)


DISTRIBUTION_PATH = "/Customer/Settings/Cubilis"  # in de Reservation Manager: Instellingen > Distributie
_DISTRIBUTION_READY = "() => document.querySelectorAll('table.tblConnections tr').length > 0"


def get_distribution(hotel_id: str, session: ChannelManagerSession | None = None) -> Distribution:
    """Koppeling tussen Reservation Manager en Channel Manager: kamertypes, tarieven en extra's met hun nummers
    aan beide kanten. Leest Instellingen > Distributie in de Reservation Manager (alleen lezen)."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_distribution(hotel_id, cm)
    page = session.lh.goto(DISTRIBUTION_PATH, ready=_DISTRIBUTION_READY)
    html = page.evaluate("() => [...document.querySelectorAll('table.tblConnections')].map(t => t.outerHTML).join('')")
    result = parse_distribution(html)
    if not result.room_types:
        raise RuntimeError("Distributie: geen kamertypes van de Channel Manager gevonden (pagina veranderd?)")
    return result


ACCOMMODATIONS_API = "/api/Accommodations"
SEARCH_API = "/api/Reservations/search"
PRINT_PATH = "/Customer/Reservations/Print/{number}"  # detail van een reservatie (HTML, alleen lezen)
STATE_API = "/api/Availability/state"
MASTER_API = "/api/Availability/master/{start}/{end}"
CHANNEL_API = "/api/Availability/v2/{start}/{end}/channel/{channel}"
PAGE_SIZE = 50
MAX_PAGES = 20
RESERVATION_STATES = {"all": 0, "active": 1, "cancelled": 2}  # filter van de reservatielijst


def _ensure_ready(session: ChannelManagerSession) -> None:
    """Eén keer een pagina van de Channel Manager openen: zet de cookies voor dit adres en meldt
    ChannelManagerTermsRequired als de voorwaarden (nog) niet aanvaard zijn."""
    if not getattr(session, "_cm_ready", False):
        session.goto("/Customer/Dashboard")
        session._cm_ready = True


def _from_row(hotel_id: str, row: ReservationRow) -> ChannelReservation:
    first, last = split_name(row.guest_name) if row.guest_name else ("", "")
    return ChannelReservation(
        hotel_id=hotel_id, number=row.number, status=row.status, channel=row.channel,
        channel_reference=row.channel_reference, booked_at=row.booked_at, arrival=row.arrival,
        departure=row.departure, guest=Guest(first_name=first, last_name=last), guests=row.guests,
        nights=row.nights, total=row.total)


def list_reservations(hotel_id: str, session: ChannelManagerSession, page_index: int = 0, state: str = "all",
                      query: str = "", take: int | None = None) -> list[ChannelReservation]:
    """Eén pagina van de reservatielijst (nieuwste boeking eerst). state: all, active of cancelled. query: zoeken op
    nummer of naam. Alleen wat in de lijst staat (geen e-mail, telefoon of prijs per nacht: zie get_reservation)."""
    _ensure_ready(session)
    body = session.get_json(SEARCH_API, {
        "query": query, "viewState": -1, "reservationStateFilter": RESERVATION_STATES[state], "dateRangeFilter": 0,
        "sortBy": 0, "sortDirection": 0, "take": take or PAGE_SIZE, "pageIndex": page_index})
    return [_from_row(hotel_id, r) for r in parse_reservation_rows(body)]


def get_reservations(hotel_id: str, since: datetime, session: ChannelManagerSession | None = None,
                     state: str = "all") -> list[ChannelReservation]:
    """Reservaties die sinds `since` geboekt zijn (nieuw, gewijzigd of geannuleerd), nieuwste eerst.

    Let op: de lijst is gesorteerd op boekdatum. Een wijziging of annulering van een oudere boeking staat dus niet
    bovenaan; die komt via de meldingsmail van Cubilis (pms/cubilis_mail.py) met het nummer, en dan get_reservation."""
    if since.tzinfo is None:
        since = since.replace(tzinfo=TZ)
    if session is None:
        with connect(hotel_id) as cm:
            return get_reservations(hotel_id, since, cm, state)
    found: list[ChannelReservation] = []
    for page_index in range(MAX_PAGES):
        rows = list_reservations(hotel_id, session, page_index, state)
        for r in rows:
            if r.booked_at and r.booked_at < since:
                return found
            found.append(r)
        if len(rows) < PAGE_SIZE:
            break
    return found


def room_types(hotel_id: str, session: ChannelManagerSession) -> dict[str, str]:
    """Kamertypes van de Channel Manager: nummer -> naam."""
    _ensure_ready(session)
    return {str(a["id"]): a.get("name") or "" for a in session.get_json(ACCOMMODATIONS_API) or []}


_PRINT_READY = "() => !!document.querySelector('#content .onderdeeltitle')"


def get_reservation(hotel_id: str, number: str, session: ChannelManagerSession | None = None) -> ChannelReservation:
    """Detail van één reservatie, op het nummer van de Channel Manager (zoals in de meldingsmail van Cubilis):
    gast (naam, e-mail van het kanaal), kamers met kamertype, tarief, personen en prijs per nacht, totaal,
    opmerkingen en betaalinfo (virtuele kaart). Leest de printpagina (alleen lezen)."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_reservation(hotel_id, number, cm)
    if not str(number).isdigit():
        raise ValueError(f"Ongeldig nummer voor de Channel Manager: {number!r}")
    page = session.goto(PRINT_PATH.format(number=number), ready=_PRINT_READY)
    p = parse_print(page.content())
    if not p.number:
        raise RuntimeError(f"Channel Manager: reservatie {number} niet gelezen (pagina veranderd?)")
    types = {name.strip().upper(): rid for rid, name in room_types(hotel_id, session).items()}
    first, last = split_name(p.guest_name) if p.guest_name else ("", "")
    status = (p.status or "").lower()
    status = ("cancelled" if re.search(r"annul|cancel", status) else
              "modified" if re.search(r"wijzig|modif", status) else "new")
    return ChannelReservation(
        hotel_id=hotel_id, number=p.number, status=status, channel=p.channel, channel_reference=p.channel_reference,
        arrival=p.arrival, departure=p.departure, arrival_time=p.arrival_time,
        guest=Guest(first_name=first, last_name=last, email=p.email),
        rooms=[ChannelRoom(room_type_id=types.get(r.room_type.strip().upper(), ""), room_type=r.room_type,
                           rate_plan=r.rate_plan, adults=r.adults, children=r.children, babies=r.babies,
                           price_per_night=r.price_per_night, total=r.total, guest_name=r.guest_name)
               for r in p.rooms],
        guests=sum((r.adults or 0) + (r.children or 0) + (r.babies or 0) for r in p.rooms) or None,
        nights=(p.departure - p.arrival).days if p.arrival and p.departure else None,
        total=p.total, currency=p.currency, virtual_card=p.virtual_card, remarks=p.remarks)


def get_channels(hotel_id: str, session: ChannelManagerSession) -> list[ChannelInfo]:
    """Kanalen (Booking.com, Expedia, eigen boekingsmodule, ...) met hun kamertypes en tarieven."""
    _ensure_ready(session)
    return parse_channels(session.get_json(STATE_API))


def get_calendar(hotel_id: str, start: date, end: date, session: ChannelManagerSession | None = None,
                 channel_id: str | int | None = None) -> list[CalendarDay]:
    """Per kamertype en dag van start tot en met end wat de Channel Manager toont.

    Zonder channel_id: de beschikbaarheid over alle kanalen (aantal vrije kamers, gesloten). Met channel_id (zie
    get_channels): per kamertype, tarief en dag de beschikbaarheid, prijs en restricties voor dat kanaal.
    Om te vergelijken met wat de eigen Reservation Manager berekent."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_calendar(hotel_id, start, end, cm, channel_id)
    _ensure_ready(session)
    if channel_id is None:
        rows = parse_master_availability(session.get_json(MASTER_API.format(start=start, end=end)))
        return [CalendarDay(day=r["day"], room_type_id=r["room_type_id"], available=r["available"],
                            closed=r["closed"]) for r in rows]
    rows = parse_channel_availability(session.get_json(CHANNEL_API.format(start=start, end=end, channel=channel_id)))
    return [CalendarDay(channel_id=str(channel_id), **r) for r in rows]


# Bewaren in de Kalender (gevonden in de code van de pagina, 12/12/2026; nog nooit gebruikt door de robot):
#   PUT /api/availability/savedaysetting/{channelId}
#       {"accommodationId": <kamertype CM>, "rateId": <tarief CM, 0 = standaard>, "dates": [{"date": "2026-12-14",
#        "availability", "price", "singleUsePrice", "minStay", "maxStay", "minStayOnArrival", "maxStayOnArrival",
#        "isClosed", "canCheckin", "canCheckout", "occupancies": []}]}
#       Zelfde velden als het antwoord van CHANNEL_API; de pagina stuurt telkens de volledige dag (alle velden).
#   PUT /api/availability/reset/{channelId} {"date", "accommodationId", "rateId", "occupancyId": 0, "field": <veld>}
#       Zet een met de hand gewijzigd veld terug (isAvailabilityManuallyChanged, isPriceManuallyChanged, ...).
#   POST /api/availability/synchronize {"dateRanges", "accommodations", "channels", "settings", "channelDeviations"}
#       Bulk: waarden van een bronkanaal naar andere kanalen kopiëren (pagina Synchroniseren / BulkUpdate).
#   Sluiten: PUT .../ToggleCloseChannel {"channelId", "date", "isClosed", "rateId"} en
#            PUT .../ToggleCloseAccommodationType {"channelId", "date", "accommodationTypeId", "isClosed", "rateId"}.
# Let op: een waarde die zo bewaard wordt, staat in de Channel Manager als "met de hand gewijzigd". Zolang de
# Lighthouse Reservation Manager de beschikbaarheid doorduwt, kan dat elkaar in de weg zitten; eerst nagaan of de
# Reservation Manager zo'n veld nog overschrijft (of reset gebruiken) voor dit aangezet wordt.
SAVE_DAY_API = "/api/availability/savedaysetting/{channel}"
RESET_API = "/api/availability/reset/{channel}"


def set_availability(hotel_id: str, room_type_id: str, days: dict[date, int],
                     session: ChannelManagerSession, channel_id: str | int = 0, rate_plan_id: str | int = 0) -> None:
    """Aantal vrije kamers per dag zetten voor een kamertype in de Channel Manager. NOG NIET GEBOUWD.

    Plan: per dag eerst de huidige dag lezen (get_calendar voor dat kanaal, kamertype en tarief), alleen
    availability aanpassen en de volledige dag terugsturen met SAVE_DAY_API (zie hierboven), want de pagina stuurt
    altijd alle velden mee. Komt er pas als de eigen Reservation Manager de Lighthouse Reservation Manager vervangt,
    achter de schakelaar [naar_channel_manager] (core/pms_copy.py, cm_allowed), alleen in PRD (core/safety.py).
    Het proces beslist wanneer."""
    raise NotImplementedError("Channel Manager: beschikbaarheid schrijven is nog niet gebouwd")


def main() -> None:
    p = argparse.ArgumentParser(description="Channel Manager lezen (alleen lezen, geen gastgegevens)")
    p.add_argument("hotel_id")
    p.add_argument("--distribution", action="store_true", help="koppeling kamertypes, tarieven en extra's tonen")
    p.add_argument("--hours", type=int, help="reservaties van de laatste uren")
    p.add_argument("--detail", help="detail van deze reservatie (nummer in de Channel Manager), zonder namen")
    p.add_argument("--calendar", type=int, help="kalender voor zoveel dagen vanaf vandaag")
    p.add_argument("--channel", help="kanaal voor de kalender (nummer, zie --channels)")
    p.add_argument("--channels", action="store_true", help="kanalen met hun kamertypes en tarieven")
    args = p.parse_args()
    with connect(args.hotel_id) as cm:
        _show(args, cm)


def _show(args, cm: ChannelManagerSession) -> None:
    from datetime import timedelta

    if args.hours:
        since = datetime.now(TZ) - timedelta(hours=args.hours)
        rows = get_reservations(args.hotel_id, since, cm)
        for r in rows:
            print(f"{r.number}  {r.status:<9} geboekt {r.booked_at:%d/%m %H:%M}  {r.arrival} > {r.departure}  "
                  f"{r.guests or '?'} pers.  {r.channel}  {r.total}")
        print(f"{len(rows)} reservaties sinds {since:%d/%m %H:%M}")
    if args.detail:
        r = get_reservation(args.hotel_id, args.detail, cm)
        print(f"{r.number} ({r.channel} {r.channel_reference})  {r.status}  {r.arrival} > {r.departure}  "
              f"totaal {r.total} {r.currency}  virtuele kaart {r.virtual_card}  e-mail {'ja' if r.guest.email else 'nee'}")
        for room in r.rooms:
            print(f"  {room.room_type_id or '?'} {room.room_type}  {room.rate_plan}  {room.adults}+{room.children}  "
                  f"{len(room.price_per_night)} nachten  {room.total}")
    if args.channels:
        for ch in get_channels(args.hotel_id, cm):
            print(f"{ch.id:>4}  {ch.name}  {'aan' if ch.enabled else 'uit'}  {len(ch.room_types)} kamertypes, "
                  f"{len(ch.rates)} tarieven")
    if args.calendar:
        start = date.today()
        days = get_calendar(args.hotel_id, start, start + timedelta(days=args.calendar - 1), cm, args.channel)
        for d in days[:200]:
            print(f"{d.day}  {d.room_type_id:>8} {d.rate_plan_id or '':>8}  vrij {d.available}  prijs {d.price}  "
                  f"min {d.min_stay}  gesloten {d.closed}")
    if args.distribution:
        d = get_distribution(args.hotel_id, cm)
        for room in d.room_types:
            rm = d.rm_unit_types.get(room.rm_unit_type_id or "", "-")
            print(f"{room.id:>8}  {room.name}  (RM {room.rm_unit_type_id or '-'}: {rm})")
            for plan in room.rate_plans:
                rm_rates = ", ".join(f"{r.id} {r.name}" for r in d.rm_rates if r.id in plan.rm_rate_ids) or "-"
                print(f"{plan.id:>12}  {plan.name}  <- RM {rm_rates}")
        print("Extra's:")
        for x in d.extras:
            print(f"{x.id:>8}  {x.name}  <- RM {', '.join(d.rm_extras.get(i, i) for i in x.rm_extra_ids) or '-'}")


if __name__ == "__main__":
    main()
