"""Channel Manager: koppeling lezen (echte pagina Instellingen > Distributie, alleen instellingen) en de sessie die
stopt bij de voorwaarden."""

from pathlib import Path

import pytest

from hotel_checkin.pms import channel_manager
from hotel_checkin.pms.channel_manager_browser import (
    ChannelManagerSession,
    ChannelManagerTermsRequired,
)
from hotel_checkin.pms.channel_manager_parse import parse_distribution

FIXTURE = Path(__file__).parent / "fixtures" / "rm_distribution_2026-12-12.html"


def test_distribution_room_types_and_rates():
    d = parse_distribution(FIXTURE.read_text(encoding="utf-8"))
    budget = d.room_type("55497")
    assert budget.name == "BUDGET DOUBLE ROOM"
    assert budget.rm_unit_type_id == "16496"
    assert d.rm_unit_types["16496"] == "BUDGET DOUBLE ROOM"
    plans = {p.id: p for p in budget.rate_plans}
    assert plans["0"].name == "Standard Rate" and plans["0"].rm_rate_ids == ["13157"]
    assert plans["133322"].rm_rate_ids == ["15876"]
    # Kamertype van de Channel Manager zonder koppeling (in deze uitsnede)
    assert d.room_type("1893").rm_unit_type_id is None


def test_distribution_rm_rates():
    d = parse_distribution(FIXTURE.read_text(encoding="utf-8"))
    rates = {r.id: r for r in d.rm_rates}
    assert rates["13161"].name == "NRF BREAKFAST EXCL"
    assert (rates["13161"].cm_rate_id, rates["13161"].cm_room_type_id) == ("124850", "55497")
    assert rates["16220"].connected is False and rates["16220"].cm_rate_id is None
    assert [r.id for r in d.rm_rate_for("55497", "0")] == ["13157"]


def test_distribution_extras():
    d = parse_distribution(FIXTURE.read_text(encoding="utf-8"))
    extras = {x.id: x for x in d.extras}
    assert extras["26834"].name == "breakfast adults" and extras["26834"].rm_extra_ids == ["1156459"]
    assert extras["27047"].name == "citytax" and extras["27047"].rm_extra_ids == []
    assert d.rm_extras["1441431"] == "Honesty bar"


def test_distribution_empty_page():
    d = parse_distribution("<html><body><p>Geen tabellen</p></body></html>")
    assert d.room_types == [] and d.rm_rates == [] and d.extras == []


class _Page:
    def __init__(self, url):
        self.url = url


def test_terms_required_is_reported():
    cm = ChannelManagerSession.__new__(ChannelManagerSession)
    cm.base = "https://channelmanager.mylighthouse.com"
    cm.lh = type("LH", (), {"page": _Page("https://channelmanager.mylighthouse.com/Customer/Conditions")})()
    with pytest.raises(ChannelManagerTermsRequired):
        cm._check_conditions()
    cm.lh.page = _Page("https://channelmanager.mylighthouse.com/Customer/Reservations")
    cm._check_conditions()  # geen fout


def test_set_availability_not_built_yet():
    with pytest.raises(NotImplementedError):
        channel_manager.set_availability("lucca", "55497", {}, session=None)


# --- API en printpagina (verzonnen gegevens in de opbouw van 12/12/2026) ---

from datetime import date, datetime

from hotel_checkin.pms.channel_manager_parse import (
    TZ,
    parse_channel_availability,
    parse_channels,
    parse_master_availability,
    parse_print,
    parse_reservation_rows,
)


def _row(i, created, state=1, status="new"):
    return {"id": 62000000 + i, "status": status, "creationDate": created, "arrivalDate": "2027-04-27T00:00:00",
            "departureDate": "2027-05-01T00:00:00", "totalAmount": 351.87, "guestName": "Jan Voorbeeld",
            "occupancy": 2, "nights": 4, "channelName": "Booking.com", "channelLogoUrl": "https://x", "state": state,
            "externalIdentifier": "5000000001", "confirmed": False, "verstuurd": False}


def test_parse_reservation_rows():
    rows = parse_reservation_rows({"pageIndex": 0, "items": [
        _row(1, "2026-12-11T20:56:49"), _row(2, "2026-12-04T13:01:00", state=3, status="modified")]})
    assert rows[0].number == "62000001" and rows[0].status == "new"
    assert rows[0].booked_at == datetime(2026, 12, 11, 20, 56, 49, tzinfo=TZ)
    assert rows[0].arrival == date(2027, 4, 27) and rows[0].nights == 4 and rows[0].guests == 2
    assert rows[0].channel == "Booking.com" and rows[0].channel_reference == "5000000001"
    assert rows[1].status == "cancelled"


class FakeSession:
    """Geeft vaste antwoorden voor de API; telt de opgevraagde pagina's."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []
        self._cm_ready = True

    def get_json(self, path, params=None):
        self.asked.append((path, dict(params or {})))
        if path == channel_manager.SEARCH_API:
            i = params["pageIndex"]
            return {"items": self.pages[i] if i < len(self.pages) else []}
        raise AssertionError(path)


def test_get_reservations_stops_at_since(monkeypatch):
    monkeypatch.setattr(channel_manager, "PAGE_SIZE", 2)
    s = FakeSession([[_row(1, "2026-12-12T10:00:00"), _row(2, "2026-12-11T10:00:00")],
                     [_row(3, "2026-12-10T10:00:00"), _row(4, "2026-12-01T10:00:00")],
                     [_row(5, "2026-11-30T10:00:00")]])
    found = channel_manager.get_reservations("lucca", datetime(2026, 12, 5), s)
    assert [r.number for r in found] == ["62000001", "62000002", "62000003"]
    assert len(s.asked) == 2  # derde pagina niet meer nodig
    assert s.asked[0][1]["reservationStateFilter"] == 0 and s.asked[0][1]["take"] == 2
    assert found[0].guest.first_name == "Jan" and found[0].guest.last_name == "Voorbeeld"


def test_parse_channels_and_calendar():
    state = {"channels": [{"id": 4, "name": "Booking.com", "isEnabled": True,
                           "accommodationTypes": [{"id": 55497, "name": "BUDGET DOUBLE ROOM"}],
                           "rates": [{"id": 124849, "name": "Flexible rate breakfast included", "rateGroupId": 1}]}],
             "groups": [{"id": 1, "name": "Expedia", "channels": [{"id": 5, "name": "Expedia", "isEnabled": False}]}]}
    chans = parse_channels(state)
    assert [(c.id, c.name, c.enabled) for c in chans] == [("4", "Booking.com", True), ("5", "Expedia", False)]
    assert chans[0].room_types == {"55497": "BUDGET DOUBLE ROOM"}
    master = parse_master_availability({"dates": [{"date": "2026-12-12T00:00:00", "availability": 5, "isClosed": False,
        "accommodationTypes": [{"id": 55497, "name": "BUDGET DOUBLE ROOM", "availability": 2, "isClosed": False}]}]})
    assert master == [{"day": date(2026, 12, 12), "room_type_id": "55497", "name": "BUDGET DOUBLE ROOM",
                       "available": 2, "closed": False}]
    per_channel = parse_channel_availability({"channelId": 4, "accommodationTypes": [{"id": 55497, "rateId": 124849,
        "dates": [{"date": "2026-12-12", "availability": 2, "price": 129.0, "singleUsePrice": 119.0, "minStay": 2,
                   "maxStay": 0, "minStayOnArrival": 0, "maxStayOnArrival": 0, "isClosed": False,
                   "canCheckin": True, "canCheckout": False}]}]})
    d = per_channel[0]
    assert d["rate_plan_id"] == "124849" and d["price"] == 129.0 and d["min_stay"] == 2
    assert d["closed_to_arrival"] is False and d["closed_to_departure"] is True


PRINT = Path(__file__).parent / "fixtures" / "cm_print_example.html"


def test_parse_print():
    p = parse_print(PRINT.read_text(encoding="utf-8"))
    assert (p.number, p.channel_reference, p.channel) == ("62000001", "5000000001", "Booking.com")
    assert (p.arrival, p.departure, p.arrival_time) == (date(2026, 12, 14), date(2026, 12, 17), "15:00")
    assert p.guest_name == "Jan Voorbeeld" and p.email.endswith("@guest.booking.com")
    assert p.total == 371.4 and p.currency == "EUR"
    room = p.rooms[0]
    assert (room.room_type, room.adults, room.children) == ("BUDGET DOUBLE ROOM", 2, 0)
    assert room.price_per_night == {date(2026, 12, 14): 123.8, date(2026, 12, 15): 123.8, date(2026, 12, 16): 123.8}
    assert room.rate_plan == "Standard rate breakfast included (Standard Rate)"
    assert p.virtual_card is True and "PRE-PAID" in p.remarks


def test_parse_print_without_payment_info():
    html = PRINT.read_text(encoding="utf-8").replace("** THIS RESERVATION HAS BEEN PRE-PAID **", "") \
        .replace("Virtual card : will be active from 14.12.2026", "").replace("Paid_by_booking.com", "Hotel collect")
    assert parse_print(html).virtual_card is False
