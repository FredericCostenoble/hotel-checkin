"""Bouwblok: Lighthouse Channel Manager (vroeger Cubilis) lezen, per hotel.

Waarom: de Reservation Manager van Lighthouse wordt op termijn vervangen door een eigen Reservation Manager; de
Channel Manager blijft. Dit blok is de laag tussen onze code en de Channel Manager. Het spreekt enkel met
Lighthouse (browserautomatisatie, robotgebruiker, zie channel_manager_browser.py) en neemt geen beslissingen.

Wat het blok aanbiedt (en de stand van zaken, 12/12/2026):
- get_distribution: de koppeling kamertypes, tarieven en extra's tussen Reservation Manager en Channel Manager
  (Instellingen > Distributie in de Reservation Manager). WERKT.
- get_reservations / get_reservation: reservaties zoals de kanalen ze binnenstuurden (nieuw, gewijzigd,
  geannuleerd), met kanaalnummer, kamertype, tarief, personen, prijs per nacht en betaalinfo.
- get_calendar: per kamertype, tarief en dag wat de Channel Manager toont (beschikbaarheid, prijs, restricties).
- set_availability: plaats voorzien voor schrijven (aantal vrije kamers per kamertype per dag), nog niet gebouwd.
De laatste drie wachten op de verkenning van de pagina's van de Channel Manager: de robotgebruiker moet daar eerst
de algemene voorwaarden aanvaarden (door een mens, niet door de robot). Tot dan geven ze ChannelManagerTermsRequired.

Hoe het nu samenhangt (verkenning 12/12/2026): de Channel Manager is PMS-gekoppeld. De Reservation Manager stuurt
beschikbaarheid, prijs, minimum/maximum verblijf, sluiten, inchecken/uitchecken en single use naar de Channel
Manager (knop Synchroniseren op Instellingen > Distributie); reservaties van de kanalen komen via de Channel Manager
in de Reservation Manager.

Testen (toont geen gastgegevens):
    python -m hotel_checkin.pms.channel_manager lucca --distribution
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import date, datetime

from hotel_checkin.core.models import Guest
from hotel_checkin.pms.channel_manager_browser import (
    ChannelManagerSession,
    ChannelManagerTermsRequired,
)
from hotel_checkin.pms.channel_manager_parse import Distribution, parse_distribution

__all__ = [
    "CalendarDay",
    "ChannelManagerSession",
    "ChannelManagerTermsRequired",
    "ChannelReservation",
    "Distribution",
    "connect",
    "get_calendar",
    "get_distribution",
    "get_reservation",
    "get_reservations",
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
    modified_at: datetime | None = None
    arrival: date | None = None
    departure: date | None = None
    guest: Guest | None = None
    rooms: list[ChannelRoom] = field(default_factory=list)
    total: float | None = None
    currency: str | None = None
    virtual_card: bool | None = None  # betaling met een virtuele kaart van het kanaal (VCC)
    payment_info: str | None = None  # betaalinfo zoals het kanaal ze meegaf
    remarks: str | None = None


@dataclass
class ChannelRoom:
    """Eén kamer van een kanaalreservatie."""
    room_type_id: str  # kamertype in de Channel Manager (zie Distribution.room_types)
    rate_plan_id: str | None = None  # tarief in de Channel Manager
    adults: int | None = None
    children: int | None = None
    price_per_night: dict[date, float] = field(default_factory=dict)
    total: float | None = None


@dataclass
class CalendarDay:
    """Wat de Channel Manager op één dag toont voor een kamertype (en tarief)."""
    day: date
    room_type_id: str
    rate_plan_id: str | None = None  # None: geldt voor het kamertype (bv. beschikbaarheid)
    available: int | None = None
    price: float | None = None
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


RESERVATIONS_PATH = "/Customer/Reservations"
CALENDAR_PATH = "/Customer/Calendar"


def get_reservations(hotel_id: str, since: datetime, session: ChannelManagerSession | None = None
                     ) -> list[ChannelReservation]:
    """Reservaties die sinds `since` binnenkwamen of wijzigden (nieuw, gewijzigd, geannuleerd), nieuwste eerst."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_reservations(hotel_id, since, cm)
    session.goto(RESERVATIONS_PATH)  # ChannelManagerTermsRequired zolang de voorwaarden niet aanvaard zijn
    raise NotImplementedError("Channel Manager: reservatielijst nog te verkennen (pms/explore_channel_manager.py)")


def get_reservation(hotel_id: str, number: str, session: ChannelManagerSession | None = None) -> ChannelReservation:
    """Detail van één reservatie, op het nummer van de Channel Manager (zoals in de meldingsmail van Cubilis)."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_reservation(hotel_id, number, cm)
    session.goto(RESERVATIONS_PATH)
    raise NotImplementedError("Channel Manager: reservatiedetail nog te verkennen (pms/explore_channel_manager.py)")


def get_calendar(hotel_id: str, start: date, end: date, session: ChannelManagerSession | None = None
                 ) -> list[CalendarDay]:
    """Per kamertype (en tarief) en per dag van start tot en met end: beschikbaarheid, prijs en restricties zoals de
    Channel Manager ze naar de kanalen stuurt. Om te vergelijken met wat de eigen Reservation Manager berekent."""
    if session is None:
        with connect(hotel_id) as cm:
            return get_calendar(hotel_id, start, end, cm)
    session.goto(CALENDAR_PATH)
    raise NotImplementedError("Channel Manager: kalender nog te verkennen (pms/explore_channel_manager.py)")


def set_availability(hotel_id: str, room_type_id: str, days: dict[date, int],
                     session: ChannelManagerSession) -> None:
    """Aantal vrije kamers per dag zetten voor een kamertype in de Channel Manager. Nog niet gebouwd.
    Komt er pas als de eigen Reservation Manager de Lighthouse Reservation Manager vervangt; alleen in PRD
    (core/safety.py), en het proces beslist wanneer."""
    raise NotImplementedError("Channel Manager: beschikbaarheid schrijven is nog niet gebouwd")


def main() -> None:
    p = argparse.ArgumentParser(description="Channel Manager lezen (alleen lezen, geen gastgegevens)")
    p.add_argument("hotel_id")
    p.add_argument("--distribution", action="store_true", help="koppeling kamertypes, tarieven en extra's tonen")
    args = p.parse_args()
    if args.distribution:
        d = get_distribution(args.hotel_id)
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
