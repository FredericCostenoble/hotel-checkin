"""Zoeken in de monitor: een telefoonnummer in eender welke vorm vindt de reservatie (admin/service.py, matches)."""

import pytest

from hotel_checkin.admin.service import search_matches as matches

SEARCH = "jan peeters cpb-4276-002731 jan@example.com +32 470 12 34 56 +33612345678"


@pytest.mark.parametrize("q", ["0470 12 34 56", "+32470123456", "0032 470/12.34.56", "0470-123456",
                               "06 12 34 56 78", "+33 6 12 34 56 78", "Peeters", "CPB-4276"])
def test_found(q):
    assert matches(q, SEARCH)


@pytest.mark.parametrize("q", ["0471 12 34 56", "+32 470 99 99 99", "janssens"])
def test_not_found(q):
    assert not matches(q, SEARCH)
