"""Reservaties uit de Channel Manager overnemen en vergelijken met de Reservation Manager (processes/cm_import.py)."""

from datetime import UTC, date, datetime

import pytest

from hotel_checkin.core.models import Guest, Reservation, ReservationStatus
from hotel_checkin import db
from hotel_checkin.guests import repository as repo
from hotel_checkin.pms.channel_manager import ChannelReservation, ChannelRoom
from hotel_checkin.processes import cm_import
from hotel_checkin.rm import store

NOW = datetime(2026, 12, 12, 17, 0, tzinfo=UTC)


@pytest.fixture(autouse=True, params=["storage", "sql"])
def setup(request, monkeypatch):
    repo.use_memory_store()
    if request.param == "sql":  # zelfde tests op Azure SQL (sqlite in het geheugen)
        db.use_sqlite()
        request.addfinalizer(db.use_none)

    class FakeSession:
        def __init__(self, hotel_id, lh=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    monkeypatch.setattr("hotel_checkin.pms.channel_manager_browser.ChannelManagerSession", FakeSession)


def _cm(number, last, a, d, status="new", ref="", guests=2):
    return ChannelReservation(hotel_id="lucca", number=number, status=status, channel="Booking.com",
                              channel_reference=ref, booked_at=NOW, arrival=a, departure=d,
                              guest=Guest(first_name="Jan", last_name=last), guests=guests,
                              rooms=[ChannelRoom(room_type_id="1", room_type="DOUBLE")])


def _rm(rid, last, a, d, status=ReservationStatus.READY_FOR_CHECKIN, remarks=None, count=2):
    repo.save_reservation(Reservation(hotel_id="lucca", reservation_id=rid, guest=Guest(first_name="Jan", last_name=last),
                                      arrival=a, departure=d, status=status, remarks=remarks, guest_count=count,
                                      rooms=["11"]))


def test_source_setting(monkeypatch):
    assert cm_import.source("lucca") == "beide" and cm_import.enabled("lucca")  # Lucca: standaard beide
    monkeypatch.setattr(cm_import.hotels, "load_hotel", lambda h: {"reservaties": {"bron": "iets"}})
    assert cm_import.source("lucca") == "reservation_manager" and not cm_import.enabled("lucca")


def test_run_matches_and_reports_differences(monkeypatch):
    _rm("rm-1", "Peeters", date(2027, 1, 2), date(2027, 1, 4), remarks="Booking.com 5551234 PrePay")
    _rm("rm-2", "Janssens", date(2027, 2, 1), date(2027, 2, 3))
    found = {"100": _cm("100", "Peeters", date(2027, 1, 2), date(2027, 1, 4), ref="5551234"),
             "101": _cm("101", "Janssens", date(2027, 2, 1), date(2027, 2, 4)),
             "102": _cm("102", "Nieuw", date(2027, 3, 1), date(2027, 3, 2)),
             "90": _cm("90", "Peeters", date(2027, 1, 2), date(2027, 1, 4), status="cancelled", ref="5551234")}
    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservations",
                        lambda h, since, cm: [found["100"], found["101"], found["102"]])
    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservation", lambda h, n, cm: found[n])
    res = cm_import.run("lucca", now=NOW)
    assert res == {"read": 3, "new": 3, "differences": 1, "unmatched": 1}
    b = {x["number"]: x for x in store.list_channel_bookings("lucca")}
    assert b["100"]["match"] == "rm-1" and b["100"]["diffs"] == []
    assert b["101"]["match"] == "rm-2" and "datums" in b["101"]["diffs"][0]
    assert b["102"]["match"] == "" and b["102"]["diffs"] == ["niet gevonden in de Reservation Manager"]
    # een annulering uit de meldingsmail: bij de volgende run opnieuw gelezen
    cm_import.request_numbers("lucca", ["90", "geen"])
    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservations", lambda h, since, cm: [])
    res = cm_import.run("lucca", now=NOW)
    assert res["read"] == 1
    assert "geannuleerd in de Channel Manager" in store.get_channel_booking("lucca", "90")["diffs"]
    assert cm_import._requested("lucca") == set()
    runs = repo.robot_runs("lucca", limit=5, task=cm_import.TASK)
    assert runs and runs[0]["ok"]


def test_run_failure_logged_and_retried(monkeypatch):
    def boom(*a):
        raise RuntimeError("weg")

    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservations", boom)
    assert cm_import.run("lucca", now=NOW)["read"] == 0
    assert repo.get_state("lucca", cm_import.STATE) is None  # volgende run vanaf hetzelfde moment
    assert not repo.robot_runs("lucca", limit=5, task=cm_import.TASK)[0]["ok"]


def test_cm_only_bookings_unplaced_on_planboard_and_placed_by_drag(monkeypatch):
    from hotel_checkin.admin import planboard as pb

    store.save_rooms("lucca", [{"unit": "u11", "room": "11", "name": "SUPERIOR DOUBLE ROOM", "position": 0},
                               {"unit": "u20", "room": "20", "name": "FAMILY APARTMENT", "position": 1}])
    _rm("rm-1", "Peeters", date(2026, 12, 20), date(2026, 12, 22))
    found = {"100": _cm("100", "Peeters", date(2026, 12, 20), date(2026, 12, 22)),
             "102": _cm("102", "Nieuw", date(2026, 12, 21), date(2026, 12, 23))}
    found["102"].rooms = [ChannelRoom(room_type_id="1", room_type="Superior Double Room", adults=2)]
    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservations", lambda h, since, cm: list(found.values()))
    monkeypatch.setattr("hotel_checkin.pms.channel_manager.get_reservation", lambda h, n, cm: found[n])
    cm_import.run("lucca", now=NOW)
    stays = store.list_stays("lucca")
    assert [(s["id"], s["unit"], s["source"]) for s in stays] == [("cm-102-1", "", "channel_manager")]
    v = pb.view("lucca", "2026-12-19", 7)["stays"][0]
    assert v["cm_only"] and v["guest"] == "Nieuw Jan" and v["room_type"] == "Superior Double Room" and v["persons"] == 2
    # plaatsen: alleen bij ons, waarschuwing bij een ander kamertype
    r = pb.edit("lucca", {"action": "move", "stay": "cm-102-1", "unit": "u20"}, "f")
    assert r["mirror"] == "local" and "geboekt als Superior Double Room" in r["warning"]
    r = pb.edit("lucca", {"action": "move", "stay": "cm-102-1", "unit": "u11"}, "f")
    assert r["warning"] == ""
    assert pb.view("lucca", "2026-12-19", 7)["stays"][0]["unit"] == "u11"
    # het planbord van Lighthouse overnemen laat de boeking uit de Channel Manager staan
    store.replace_stays("lucca", "2026-12-01", "2027-01-31", [])
    assert [s["id"] for s in store.list_stays("lucca")] == ["cm-102-1"]
    # zodra de boeking in de Reservation Manager staat, verdwijnt ze van Niet geplaatst
    _rm("rm-2", "Nieuw", date(2026, 12, 21), date(2026, 12, 23))
    cm_import.run("lucca", now=NOW)
    assert store.list_stays("lucca") == []
