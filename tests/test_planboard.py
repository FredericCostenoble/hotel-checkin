"""Eigen Reservation Manager, fase 1: planbord overnemen (processes/planboard_sync.py, rm/store.py) en tonen
(admin/planboard.py)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from hotel_checkin.core.models import Guest, Reservation
from hotel_checkin import db
from hotel_checkin.guests import repository as repo
from hotel_checkin.processes import planboard_sync as ps
from hotel_checkin.rm import store

TODAY = date(2026, 12, 12)
U1, U2 = "unit-1", "unit-2"


@pytest.fixture(autouse=True, params=["storage", "sql"])
def setup(request, monkeypatch):
    repo.use_memory_store()
    if request.param == "sql":  # zelfde tests op Azure SQL (sqlite in het geheugen)
        db.use_sqlite()
        request.addfinalizer(db.use_none)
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


# ---------------------------------------------------------------- wijzigen op het planbord en naar Lighthouse

from hotel_checkin.admin import planboard as pb  # noqa: E402
from hotel_checkin.core import pms_copy  # noqa: E402
from hotel_checkin.processes import planboard_mirror as pm  # noqa: E402


def _copy(monkeypatch, **values):
    base = pms_copy.hotels.load_hotel_file("lucca").get("naar_lighthouse", {})
    monkeypatch.setattr(pms_copy, "settings", lambda hotel_id: {**base, **values})


def _board(guest="Meersseman Seppe", labels=("ONTBIJT",)):
    store.save_rooms("lucca", [{"unit": U1, "room": "11", "name": "DOUBLE ROOM", "position": 0}])
    store.replace_stays("lucca", "2026-12-01", "2027-01-31", [
        {"id": "acc-1", "kind": "stay", "reservation": "res-1", "unit": U1, "room": "11", "arrival": "2026-12-13",
         "departure": "2026-12-16", "persons": 2, "labels": list(labels), "guest_name": guest}])
    repo.set_state("lucca", ps.LABELS_STATE, '["BABY BED", "ONTBIJT", "UPGRADE"]')


def test_pms_copy_master_and_kinds(monkeypatch):
    _copy(monkeypatch)
    assert pms_copy.allowed("lucca", "pincode") and not pms_copy.allowed("lucca", "labels")
    _copy(monkeypatch, labels=True)
    assert pms_copy.allowed("lucca", "labels")
    _copy(monkeypatch, alles=False, labels=True)
    assert not pms_copy.allowed("lucca", "labels") and not pms_copy.allowed("lucca", "pincode")
    _copy(monkeypatch, pincode="false")
    assert not pms_copy.allowed("lucca", "pincode") and pms_copy.allowed("lucca", "status")
    with pytest.raises(ValueError):
        pms_copy.allowed("lucca", "iets")


def test_label_edit_local_when_copy_off(monkeypatch):
    _copy(monkeypatch, labels=False)
    _board()
    r = pb.edit("lucca", {"action": "label", "stay": "acc-1", "label": "BABY BED", "on": True}, "frederic")
    assert r["mirror"] == "local"
    v = pb.view("lucca", "2026-12-12", 7)
    assert v["stays"][0]["labels"] == ["BABY BED", "ONTBIJT"] and not v["to_lighthouse"]
    assert v["stays"][0]["edits"][0]["by"] == "frederic"
    # opnieuw overnemen uit Lighthouse (zonder BABY BED) laat ons label staan
    _board()
    assert pb.view("lucca", "2026-12-12", 7)["stays"][0]["labels"] == ["BABY BED", "ONTBIJT"]
    assert pm.pending("lucca") == []
    with pytest.raises(ValueError):
        pb.edit("lucca", {"action": "label", "stay": "acc-1", "label": "ONBEKEND", "on": True}, "x")


def test_label_edit_sent_to_lighthouse(monkeypatch):
    _copy(monkeypatch, labels=True)
    _board()
    pb.edit("lucca", {"action": "label", "stay": "acc-1", "label": "ONTBIJT", "on": False}, "frederic")
    pb.edit("lucca", {"action": "label", "stay": "acc-1", "label": "UPGRADE", "on": True}, "frederic")
    assert len(pm.pending("lucca")) == 2
    sent = []
    monkeypatch.setattr("hotel_checkin.pms.lighthouse.reservation_labels", lambda h, rid, a, d, lh: {
        "rooms": [{"accommodation_id": "ACC-1", "unit": U1, "labels": ["id-ontbijt", "id-x"]}],
        "names": {"ONTBIJT": "id-ontbijt", "UPGRADE": "id-up"}})
    monkeypatch.setattr("hotel_checkin.pms.lighthouse.set_labels",
                        lambda h, rid, acc, ids, lh: sent.append(list(ids)))
    res = pm.run("lucca", lh=object())
    assert res == {"done": 2, "local": 0, "errors": 0}
    assert sent == [["id-x"], ["id-ontbijt", "id-x", "id-up"]]  # telkens gelezen wat er staat (nep: hetzelfde)
    assert pm.pending("lucca") == []
    assert {e["mirror"] for e in store.list_edits("lucca")} == {"done"}


def test_mirror_only_for_test_guest_outside_prd(monkeypatch):
    monkeypatch.setenv("APP_ENV", "tst")
    _copy(monkeypatch, labels=True)
    _board(guest="Janssens Jan")
    pb.edit("lucca", {"action": "label", "stay": "acc-1", "label": "UPGRADE", "on": True}, "frederic")
    monkeypatch.setattr("hotel_checkin.pms.lighthouse.set_labels", lambda *a: pytest.fail("mag niet schrijven"))
    res = pm.run("lucca", lh=object())
    assert res["local"] == 1 and store.list_edits("lucca")[0]["mirror"] == "local"
    # het label blijft bij ons zichtbaar
    assert "UPGRADE" in pb.view("lucca", "2026-12-12", 7)["stays"][0]["labels"]


def test_out_of_order_own_block(monkeypatch):
    _board()
    r = pb.edit("lucca", {"action": "ooo", "unit": U1, "start": "2026-12-20", "end": "2026-12-22", "note": "verf"}, "f")
    assert r["mirror"] == "manual"
    own = [s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["kind"] == "out_of_order"]
    assert len(own) == 1 and own[0]["own"] and own[0]["departure"] == "2026-12-23"
    _board()  # overnemen uit Lighthouse haalt onze periode niet weg
    own = [s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["kind"] == "out_of_order"]
    assert len(own) == 1
    pb.edit("lucca", {"action": "ooo_remove", "id": own[0]["id"]}, "f")
    assert not [s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["kind"] == "out_of_order"]
    with pytest.raises(ValueError):
        pb.edit("lucca", {"action": "ooo_remove", "id": "acc-1"}, "f")
    with pytest.raises(ValueError):
        pb.edit("lucca", {"action": "ooo", "unit": U1, "start": "2026-12-22", "end": "2026-12-20"}, "f")


def test_move_only_to_free_room_same_period(monkeypatch):
    _copy(monkeypatch)
    _board()
    store.save_rooms("lucca", [{"unit": U1, "room": "11", "name": "DOUBLE ROOM", "position": 0},
                               {"unit": U2, "room": "20", "name": "FAMILY APARTMENT", "position": 1},
                               {"unit": "unit-3", "room": "14", "name": "SMALL", "position": 2}])
    store.replace_stays("lucca", "2026-12-01", "2027-01-31", [
        {"id": "acc-1", "kind": "stay", "reservation": "res-1", "unit": U1, "room": "11", "arrival": "2026-12-13",
         "departure": "2026-12-16", "persons": 2, "labels": [], "guest_name": "A"},
        {"id": "acc-2", "kind": "stay", "reservation": "res-2", "unit": U2, "room": "20", "arrival": "2026-12-15",
         "departure": "2026-12-17", "persons": 2, "labels": [], "guest_name": "B"},
        {"id": "acc-3", "kind": "stay", "reservation": "res-3", "unit": "unit-3", "room": "14", "arrival": "2026-12-16",
         "departure": "2026-12-18", "persons": 2, "labels": [], "guest_name": "C"}])
    with pytest.raises(ValueError):  # kamer 20 is bezet op 15/12
        pb.edit("lucca", {"action": "move", "stay": "acc-1", "unit": U2}, "f")
    r = pb.edit("lucca", {"action": "move", "stay": "acc-1", "unit": "unit-3"}, "f")  # vertrek 16 = aankomst C: vrij
    assert r["mirror"] == "local"
    s1 = next(s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["id"] == "acc-1")
    assert s1["unit"] == "unit-3" and s1["moved_from"] == U1 and (s1["arrival"], s1["departure"]) == ("2026-12-13", "2026-12-16")
    assert s1["edits"][-1]["from_room"] == "11" and s1["edits"][-1]["to_room"] == "14"
    # kamer 11 is nu vrij voor B? Nee, B overlapt met niemand in 11 meer: mag
    pb.edit("lucca", {"action": "move", "stay": "acc-2", "unit": U1}, "f")
    # Lighthouse zelf verplaatst A naar kamer 20: de bron geldt weer
    store.replace_stays("lucca", "2026-12-01", "2027-01-31", [
        {"id": "acc-1", "kind": "stay", "reservation": "res-1", "unit": U2, "room": "20", "arrival": "2026-12-13",
         "departure": "2026-12-16", "persons": 2, "labels": [], "guest_name": "A"}])
    assert next(s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["id"] == "acc-1")["unit"] == U2
    _copy(monkeypatch, kamer=True)
    assert pm.initial_state("lucca", "move") == "pending"


def test_channel_manager_switch_off_by_default(monkeypatch):
    assert not pms_copy.cm_allowed("lucca", "beschikbaarheid")
    monkeypatch.setattr(pms_copy, "cm_settings", lambda h: {"alles": True, "beschikbaarheid": True})
    assert pms_copy.cm_allowed("lucca", "beschikbaarheid")
    monkeypatch.setattr(pms_copy, "cm_settings", lambda h: {"alles": False, "beschikbaarheid": True})
    assert not pms_copy.cm_allowed("lucca", "beschikbaarheid")


def test_move_sent_to_lighthouse(monkeypatch):
    _copy(monkeypatch, kamer=True)
    _board()
    store.save_rooms("lucca", [{"unit": U1, "room": "11", "name": "D", "position": 0},
                               {"unit": U2, "room": "20", "name": "F", "position": 1}])
    pb.edit("lucca", {"action": "move", "stay": "acc-1", "unit": U2}, "f")
    calls = []
    monkeypatch.setattr("hotel_checkin.pms.lighthouse.move_accommodation", lambda *a: calls.append(a[1:7]))
    assert pm.run("lucca", lh=object())["done"] == 1
    assert calls == [("res-1", "acc-1", U1, U2, date(2026, 12, 13), date(2026, 12, 16))]
    assert store.list_edits("lucca")[-1]["mirror"] == "done"
    def lh_unit(unit):  # planbord opnieuw overgenomen uit Lighthouse
        store.replace_stays("lucca", "2026-12-01", "2027-01-31", [
            {"id": "acc-1", "kind": "stay", "reservation": "res-1", "unit": unit, "room": "", "arrival": "2026-12-13",
             "departure": "2026-12-16", "persons": 2, "labels": [], "guest_name": "Meersseman Seppe"}])

    lh_unit(U2)
    pb.edit("lucca", {"action": "move", "stay": "acc-1", "unit": U1}, "f")  # terug naar 11
    lh_unit("unit-3")  # intussen in Lighthouse zelf naar een andere kamer: niet verplaatsen
    assert pm.run("lucca", lh=object())["errors"] == 1 and len(calls) == 1


def test_dates_change_same_room(monkeypatch):
    _copy(monkeypatch, datums=True)
    _board()
    store.replace_stays("lucca", "2026-12-01", "2027-01-31", [
        {"id": "acc-1", "kind": "stay", "reservation": "res-1", "unit": U1, "room": "11", "arrival": "2026-12-13",
         "departure": "2026-12-16", "persons": 2, "labels": [], "guest_name": "Meersseman Seppe"},
        {"id": "acc-2", "kind": "stay", "reservation": "res-2", "unit": U1, "room": "11", "arrival": "2026-12-18",
         "departure": "2026-12-20", "persons": 2, "labels": [], "guest_name": "B"}])
    with pytest.raises(ValueError):  # kamer bezet vanaf 18/12
        pb.edit("lucca", {"action": "dates", "stay": "acc-1", "arrival": "2026-12-14", "departure": "2026-12-19"}, "f")
    with pytest.raises(ValueError):
        pb.edit("lucca", {"action": "dates", "stay": "acc-1", "arrival": "2026-12-14", "departure": "2026-12-14"}, "f")
    r = pb.edit("lucca", {"action": "dates", "stay": "acc-1", "arrival": "2026-12-14", "departure": "2026-12-18"}, "f")
    assert r["mirror"] == "pending" and store.list_edits("lucca")[-1]["cm"] == "off"
    s1 = next(s for s in pb.view("lucca", "2026-12-12", 14)["stays"] if s["id"] == "acc-1")
    assert (s1["arrival"], s1["departure"], s1["dates_changed"]) == ("2026-12-14", "2026-12-18", True)
    # de controle op vrije kamers gebruikt de nieuwe datums
    store.save_rooms("lucca", [{"unit": U1, "room": "11", "name": "D", "position": 0},
                               {"unit": U2, "room": "20", "name": "F", "position": 1}])
    with pytest.raises(ValueError):  # B vroeger laten aankomen botst met de nieuwe datums van acc-1 (tot 18/12)
        pb.edit("lucca", {"action": "dates", "stay": "acc-2", "arrival": "2026-12-17", "departure": "2026-12-20"}, "f")
    calls = []
    monkeypatch.setattr("hotel_checkin.pms.lighthouse.move_accommodation", lambda *a, **k: calls.append((a[3:7], k)))
    assert pm.run("lucca", lh=object())["done"] == 1
    assert calls == [((U1, U1, date(2026, 12, 13), date(2026, 12, 16)),
                      {"new_arrival": date(2026, 12, 14), "new_departure": date(2026, 12, 18)})]
