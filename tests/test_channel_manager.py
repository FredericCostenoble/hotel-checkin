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
