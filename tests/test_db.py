"""Azure SQL (db/): schema, tabellen zoals Table Storage, eenmalige overname uit Table Storage. sqlite in de tests."""

import pytest

from hotel_checkin import db
from hotel_checkin.db import migrate, tables
from hotel_checkin.guests import repository as repo
from hotel_checkin.rm import store


@pytest.fixture(autouse=True)
def setup(request):
    repo.use_memory_store()
    yield
    db.use_none()


def test_off_without_settings(monkeypatch):
    monkeypatch.delenv("SQL_SERVER", raising=False)
    assert not db.enabled()
    monkeypatch.setenv("SQL_SERVER", "x.database.windows.net")
    monkeypatch.setenv("SQL_DATABASE", "checkin")
    assert db.enabled()


def test_schema_runs_once():
    db.use_sqlite()
    assert migrate.apply() == []  # use_sqlite deed versie 1 al


def test_copy_from_table_storage_once():
    # eerst in Table Storage (zoals vandaag in TST en PRD)
    store.save_rooms("lucca", [{"unit": "u1", "room": "11", "name": "DOUBLE", "position": 0}])
    store.add_edit("lucca", {"kind": "label", "stay": "s1", "label": "ONTBIJT", "on": True, "mirror": "pending"})
    db.use_sqlite()
    rooms = store.list_rooms("lucca")
    assert [r["room"] for r in rooms] == ["11"] and rooms[0]["position"] == 0
    e = store.list_edits("lucca")[0]
    assert e["on"] is True and e["label"] == "ONTBIJT" and e["mirror"] == "pending"
    # tweede keer niets meer overnemen
    assert tables.copy_from_storage("Rooms") == -1


def test_upsert_merges_like_table_storage():
    db.use_sqlite()
    t = db.table("ChannelBookings")
    t.upsert_entity({"PartitionKey": "lucca", "RowKey": "1", "number": "1", "arrival": "2026-12-20", "x": 1})
    t.upsert_entity({"PartitionKey": "lucca", "RowKey": "1", "y": 2})
    e = t.get_entity("lucca", "1")
    assert e["x"] == 1 and e["y"] == 2 and e["arrival"] == "2026-12-20"
    with pytest.raises(KeyError):
        t.get_entity("lucca", "2")


def test_grant_checks_input():
    with pytest.raises(ValueError):
        migrate.grant("x]; DROP TABLE Stays; --", "00000000-0000-0000-0000-000000000000")
    assert migrate._sid("12345678-1234-1234-1234-123456789abc") == "0x78563412341234121234123456789ABC"
