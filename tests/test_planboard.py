"""Eigen Reservation Manager, fase 1: planbord overnemen (processes/planboard_sync.py, rm/store.py) en tonen
(admin/planboard.py)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from hotel_checkin.core.models import Guest, Reservation
from hotel_checkin.guests import repository as repo
from hotel_checkin.processes import planboard_sync as ps
from hotel_checkin.rm import store

TODAY = date(2026, 12, 12)
U1, U2 = "unit-1", "unit-2"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    repo.use_memory_store()
    monkeypatch.setattr(ps.clock, "today", lambda hotel_id: TODAY)


def _part(stays, ooo=()):
    return {"units": {U1: {"room": "11", "name": "DOUBLE ROOM"}, U2: {"room": "20", "name": "FAMILY APARTMENT"}},
            "stays": [{"reservation": r, "accommodation": a, "unit": u, "room": "", "arrival": f, "departure": t,
                       "persons": p, "labels": lb} for r, a, u, f, t, p, lb in stays],
            "out_of_order": [{"unit": u, "room": "", "date": d} for u, d in ooo]}


def test_merge_joins_chunks_and_out_of_order_periods():
    a = _part([("res-1", "acc-1", U1, "2026-12-13", "2026-12-16", 2, ["ONTBIJT"])], [(U2, "2026-12-20"), (U2, "2026-12-21")])
    b = _part([("res-1", "acc-1", U1, "2026-12-13", "2026-12-16", 2, ["ONTBIJT"])], [(U2, "2026-12-22"), (U2, "2026-12-30")])
    rooms, stays = ps.merge([a, b])
    assert [r["room"] for r in rooms] == ["11", "20"] and [r["position"] for r in rooms] == [0, 1]
    assert len([s for s in stays if s["kind"] == "stay"]) == 1
    ooo = sorted((s["arrival"], s["departure"]) for s in stays if s["kind"] == "out_of_order")
    assert ooo == [("2026-12-20", "2026-12-23"), ("2026-12-30", "2026-12-31")]


def test_unplaced_reservation_has_no_unit():
    _, stays = ps.merge([_part([("res-9", "acc-9", "00000000-0000-0000-0000-000000000000", "2027-01-02",
                                 "2027-01-04", 1, [])])])
    assert stays[0]["unit"] == ""


def test_run_saves_and_removes_moved_stays(monkeypatch):
    calls = []
    board = {"stays": [("res-1", "acc-1", U1, "2026-12-13", "2026-12-16", 2, []),
                       ("res-2", "acc-2", U2, "2027-01-10", "2027-01-12", 4, ["BABY BED"])]}

    def fake(hotel_id, a, b, lh):
        calls.append((a, b))
        return _part([s for s in board["stays"] if s[3] < b.isoformat() and s[4] > a.isoformat()])

    monkeypatch.setattr("hotel_checkin.pms.lighthouse.planboard_stays", fake)
    res = ps.run("lucca", lh=object())
    assert calls[0][0] == TODAY - timedelta(days=7) and calls[-1][1] == TODAY + timedelta(days=180)
    assert all((b - a).days <= ps.CHUNK_DAYS for a, b in calls)
    assert res["saved"] == 2 and res["changed"] == 2
    assert {s["id"] for s in store.list_stays("lucca")} == {"acc-1", "acc-2"}
    assert store.list_stays("lucca", "2027-01-01", "2027-02-01")[0]["labels"] == ["BABY BED"]
    # res-2 geannuleerd in Lighthouse: verdwijnt ook bij ons; ongewijzigd telt niet als gewijzigd
    board["stays"].pop()
    res = ps.run("lucca", lh=object())
    assert res == {"saved": 1, "changed": 0, "removed": 1}
    assert [s["id"] for s in store.list_stays("lucca")] == ["acc-1"]
    assert ps.last_sync("lucca")["stays"] == 1
    assert repo.robot_runs("lucca", task=ps.TASK)[0]["ok"]


def test_run_logs_failure(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("planbord niet gelezen (500)")

    monkeypatch.setattr("hotel_checkin.pms.lighthouse.planboard_stays", boom)
    assert "error" in ps.run("lucca", lh=object())
    run = repo.robot_runs("lucca", task=ps.TASK)[0]
    assert not run["ok"] and "500" in run["error"]


def test_due_follows_interval():
    assert ps.due("lucca")
    repo.set_state("lucca", ps.STATE, '{"at": "%s"}' % datetime.now(UTC).isoformat())
    assert not ps.due("lucca")
    assert ps.due("lucca", datetime.now(UTC) + timedelta(minutes=60))


def test_view_joins_reservation(monkeypatch):
    from hotel_checkin.admin import planboard

    monkeypatch.setattr("hotel_checkin.core.clock.today", lambda hotel_id: TODAY)
    store.save_rooms("lucca", [{"unit": U1, "room": "11", "name": "DOUBLE ROOM", "position": 0}])
    store.replace_stays("lucca", "2026-12-01", "2027-01-01", [
        {"id": "acc-1", "reservation": "abc-1", "unit": U1, "room": "11", "arrival": "2026-12-13",
         "departure": "2026-12-16", "persons": 2, "labels": ["ONTBIJT"]},
        {"id": "acc-old", "reservation": "abc-0", "unit": U1, "room": "11", "arrival": "2026-11-01",
         "departure": "2026-11-03", "persons": 2, "labels": []}])
    repo.save_reservation(Reservation("lucca", "ABC-1", Guest("Ann", "Brand"), date(2026, 12, 13), date(2026, 12, 16),
                                      booking_number="CPB-1", paid=True))
    v = planboard.view("lucca", "", 21)
    assert v["start"] == "2026-12-11" and v["rooms"][0]["room"] == "11"
    assert len(v["stays"]) == 1
    s = v["stays"][0]
    assert s["guest"] == "Ann Brand" and s["paid"] is True and s["reservation"] == "ABC-1" and s["labels"] == ["ONTBIJT"]


def test_guest_name_kept_and_old_stays_pruned():
    _, stays = ps.merge([{"units": {}, "stays": [{"reservation": "r", "accommodation": "a", "unit": U1, "room": "11",
                                                  "arrival": "2026-12-13", "departure": "2026-12-14", "persons": 1,
                                                  "labels": [], "guest": "Ann Brand"}], "out_of_order": []}])
    assert stays[0]["guest_name"] == "Ann Brand"
    store.replace_stays("lucca", "2026-01-01", "2027-01-01", stays + [
        {"id": "old", "reservation": "x", "unit": U1, "room": "11", "arrival": "2026-09-01", "departure": "2026-09-03"}])
    assert store.prune_stays("lucca", "2026-10-13") == 1
    assert [s["guest_name"] for s in store.list_stays("lucca")] == ["Ann Brand"]
