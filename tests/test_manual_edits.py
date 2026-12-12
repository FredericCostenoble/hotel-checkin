"""Contact- en facturatiegegevens aangepast in de monitor (zijpaneel van het planbord): alleen bij ons, en de robot
overschrijft ze niet meer."""

from datetime import UTC, date, datetime, timedelta

import pytest

from hotel_checkin.admin import service as admin
from hotel_checkin.core.models import Guest, Reservation
from hotel_checkin.guests import profiles
from hotel_checkin.guests import repository as repo
from hotel_checkin.processes import guest_profiles as gp


@pytest.fixture(autouse=True)
def memory():
    repo.use_memory_store()


def _res(rid="m1", email="old@example.com", phone="+32470000001"):
    arr = date.today() + timedelta(days=5)
    r = Reservation("lucca", rid, Guest("Jan", "Voorbeeld", email=email, phone=phone), arr, arr + timedelta(days=2),
                    rooms=["12"], source="Booking.com")
    return repo.save_reservation(r)


def test_edit_contact_wins_over_robot():
    _res()
    out = admin.edit_contact("lucca", "m1", {"first_name": "Jan", "last_name": "Nieuw", "email": "NEW@example.com",
                                             "phone": "0470 12 34 56"}, "frederic@x")
    assert out["ok"], out
    r = repo.get_reservation("lucca", "m1")
    assert (r.guest.last_name, r.guest.email, r.guest.phone) == ("Nieuw", "new@example.com", "+32470123456")
    assert r.contact_edited_by == "frederic@x" and r.contact_edited_at
    # De robot leest Lighthouse opnieuw en bewaart alles: de aanpassing blijft
    robot = Reservation("lucca", "m1", Guest("Jan", "Voorbeeld", email="old@example.com", phone="+32470000001"),
                        r.arrival, r.departure, rooms=["12"], source="Booking.com")
    repo.save_reservation(robot)
    r = repo.get_reservation("lucca", "m1")
    assert (r.guest.last_name, r.guest.email) == ("Nieuw", "new@example.com")
    # Ook een bewaring van alleen de lijstvelden (naam) verandert de naam niet
    robot.guest.last_name = "Anders"
    repo.save_reservation(robot, fields=repo.LIST_FIELDS)
    assert repo.get_reservation("lucca", "m1").guest.last_name == "Nieuw"


def test_form_after_manual_edit_wins():
    _res()
    admin.edit_contact("lucca", "m1", {"first_name": "Jan", "last_name": "V", "email": "a@example.com"}, "")
    r = repo.get_reservation("lucca", "m1")
    r.guest.email, r.checkin_completed_at = "form@example.com", datetime.now(UTC) + timedelta(seconds=5)
    repo.save_reservation(r)
    assert repo.get_reservation("lucca", "m1").guest.email == "form@example.com"


def test_edit_contact_validates():
    _res()
    assert not admin.edit_contact("lucca", "m1", {"first_name": "Jan", "email": "geen-adres"}, "")["ok"]
    assert not admin.edit_contact("lucca", "m1", {"first_name": "", "last_name": ""}, "")["ok"]
    assert not admin.edit_contact("lucca", "x", {"first_name": "Jan"}, "")["ok"]


def test_billing_kept_and_copied_to_profile():
    r = gp.link(_res())
    out = admin.edit_billing("lucca", "m1", {"company": "Voorbeeld BV", "vat": "be 0123.456.789", "city": "Gent",
                                             "country": "be"})
    assert out["ok"], out
    stored = repo.get_reservation("lucca", "m1")
    assert stored.billing == {"company": "Voorbeeld BV", "vat": "BE0123456789", "city": "Gent", "country": "BE"}
    assert profiles.get_profile("lucca", r.guest_id).billing["company"] == "Voorbeeld BV"
    # Een volledige bewaring door de robot (zonder facturatie) laat ze staan
    robot = Reservation("lucca", "m1", Guest("Jan", "Voorbeeld", email="old@example.com"), stored.arrival,
                        stored.departure, rooms=["12"])
    repo.save_reservation(robot)
    assert repo.get_reservation("lucca", "m1").billing["vat"] == "BE0123456789"
    assert not admin.edit_billing("lucca", "m1", {"vat": "123"})["ok"]
    # In de monitor: het voorstel uit het gastprofiel voor een reservatie zonder eigen facturatie
    gp.link(_res("m2"))
    row = next(x for x in admin.reservations("lucca") if x["id"] == "m2")
    assert row["billing"] == {} and row["profile_billing"]["company"] == "Voorbeeld BV"
