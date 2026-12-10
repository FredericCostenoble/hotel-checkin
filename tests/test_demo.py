"""Testpagina met mock-reservaties (processes/demo.py): alleen buiten PRD, eigen tabel, berichten naar het ingegeven
adres, stappen strikt in volgorde, gesimuleerde tijd."""

from datetime import timedelta

import pytest

from hotel_checkin.core import clock
from hotel_checkin.guests import repository as repo
from hotel_checkin.messaging import email
from hotel_checkin.processes import demo


class _Resp:
    status_code = 202
    text = ""
    headers: dict = {}

    def json(self):
        return {}


@pytest.fixture
def mails(monkeypatch):
    repo.use_memory_store()
    monkeypatch.setenv("APP_ENV", "tst")
    sent = []

    class _Http:
        def post(self, url, json=None, **kw):
            sent.append(json["message"])
            return _Resp()
    monkeypatch.setattr(email.clients, "http", lambda: _Http())
    monkeypatch.setattr(email, "_get_token", lambda *a, **k: "t")
    return sent


def _new(**kw):
    today = clock.today("lucca")
    data = {"source": "booking", "first_name": "Anna", "last_name": "Demo", "email": "anna@example.com",
            "arrival": (today + timedelta(days=10)).isoformat(), "departure": (today + timedelta(days=12)).isoformat(),
            "room": "16", "pay_state": "room_paid", **kw}
    return demo.create("lucca", data, "tester")


def test_not_in_production(monkeypatch):
    repo.use_memory_store()
    monkeypatch.setenv("APP_ENV", "prd")
    assert not demo.available()
    with pytest.raises(demo.DemoError):
        _new()
    assert repo.list_mock_reservations("lucca") == []


def test_mock_is_isolated_and_steps_in_order(mails):
    v = _new()
    rid = v["id"]
    assert rid.startswith("mock-") and v["next"] == "confirmation"
    # de robot en de lijsten zien hem niet
    assert repo.list_reservations("lucca") == []
    assert [r.reservation_id for r in repo.list_mock_reservations("lucca")] == [rid]
    with pytest.raises(demo.DemoError):
        demo.run_step("lucca", rid, "access_code", "tester")  # niet in volgorde
    v = demo.run_step("lucca", rid, "confirmation", "tester")
    # naar het ingegeven adres, niet naar het testadres van het hotel
    assert mails and mails[-1]["toRecipients"][0]["emailAddress"]["address"] == "anna@example.com"
    assert mails[-1]["subject"].startswith("[DEMO] ")
    assert v["steps"][1]["state"] == "done" and v["next"] == "reminder"
    # berichten van mock-reservaties staan niet bij die van het hotel
    assert repo.messages_for_hotel("lucca") == {}
    assert repo.messages_for("lucca", rid)
    # gesimuleerde tijd schuift mee
    v = demo.run_step("lucca", rid, "reminder", "tester")
    assert v["sim_now"][:10] == (clock.today("lucca") + timedelta(days=3)).isoformat()
    v = demo.run_step("lucca", rid, "pay_request", "tester")
    assert v["steps"][3]["state"] == "done"  # toeristenbelasting staat open: betaallink
    v = demo.run_step("lucca", rid, "salto_pin", "tester")
    assert len(v["pins"]) == 1 and len(v["pins"][0]) == 4
    assert any(e["k"] == "pin_granted" and e["p"]["pin"] == v["pins"][0] for e in v["steps"][4]["events"])
    assert v["steps"][4]["by"] == "tester" and v["steps"][4]["real_at"]
    for step in ("pms_sync", "access_code", "arrival", "departure", "thank_you"):
        v = demo.run_step("lucca", rid, step, "tester")
    assert v["next"] is None
    assert any(v["pins"][0] in m["body"]["content"] for m in mails)  # pincode in de code-mail


def test_unpaid_blocks_pin_until_payment(mails):
    rid = _new(pay_state="unpaid")["id"]
    for step in ("confirmation", "reminder", "pay_request"):
        demo.run_step("lucca", rid, step, "t")
    with pytest.raises(demo.DemoError):
        demo.run_step("lucca", rid, "salto_pin", "t")
    demo.simulate_payment("lucca", rid, "test")
    assert demo.run_step("lucca", rid, "salto_pin", "t")["pins"]


def test_restart_and_delete(mails):
    rid = _new()["id"]
    demo.run_step("lucca", rid, "confirmation", "t")
    new = demo.restart("lucca", rid, "t")
    assert new["id"] != rid and new["next"] == "confirmation"
    assert repo.get_reservation("lucca", rid) is None
    demo.delete("lucca", new["id"])
    assert repo.list_mock_reservations("lucca") == []


def test_routes_closed_in_prd_and_list_badge(mails, monkeypatch):
    import json
    import sys
    from pathlib import Path

    import azure.functions as func

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import function_app as fa

    monkeypatch.setenv("ADMIN_AUTH", "easyauth")
    h = {"x-ms-client-principal-name": "frederic@hotellucca.be", "x-monitor": "1"}
    fn = lambda b: b.build().get_user_function()  # noqa: E731
    req = lambda url, params, method="GET", body=b"", q=None: func.HttpRequest(  # noqa: E731
        method, url, headers=h, route_params=params, params=q or {}, body=body)
    v = _new()
    # in TST: lijst met de mock-reservatie, ook in de reservatielijst van de monitor met mock = true
    r = fn(fa.admin_api)(req("/api/monitor/lucca/demo", {"hotel": "lucca", "what": "demo"}))
    assert r.status_code == 200 and json.loads(r.get_body())["items"][0]["id"] == v["id"]
    r = fn(fa.admin_api)(req("/api/monitor/lucca/reservations", {"hotel": "lucca", "what": "reservations"},
                             q={"page": "1"}))
    items = json.loads(r.get_body())["items"]
    assert [x["mock"] for x in items] == [True] and items[0]["lighthouse_url"] == ""
    r = fn(fa.admin_api)(req("/api/monitor/lucca/demo", {"hotel": "lucca", "what": "demo"}, "POST",
                             json.dumps({"id": v["id"], "step": "reminder"}).encode(), {"action": "step"}))
    assert r.status_code == 400 and "Eerst" in json.loads(r.get_body())["error"]
    token = repo.get_reservation("lucca", v["id"]).token
    page = fn(fa.demo_pay)(func.HttpRequest("GET", "/api/demo/pay/x", route_params={"token": token}, body=b""))
    assert page.status_code == 200 and b"DEMO" in page.get_body()
    assert fn(fa.admin_page)(req("/monitor/demo.html", {"path": "demo.html"})).status_code == 200
    # in PRD bestaat niets hiervan
    monkeypatch.setenv("APP_ENV", "prd")
    assert fn(fa.admin_api)(req("/api/monitor/lucca/demo", {"hotel": "lucca", "what": "demo"})).status_code == 404
    assert fn(fa.admin_page)(req("/monitor/demo.html", {"path": "demo.html"})).status_code == 404
    assert fn(fa.demo_pay)(func.HttpRequest("GET", "/x", route_params={"token": token}, body=b"")).status_code == 404


def test_delete_all_leaves_real_reservations(mails):
    from hotel_checkin.core.models import Guest, Reservation

    today = clock.today("lucca")
    real = repo.save_reservation(Reservation("lucca", "real-1", Guest("Echte", "Gast", email="e@x.be"),
                                             today + timedelta(days=5), today + timedelta(days=6)))
    a, b = _new()["id"], _new()["id"]
    demo.run_step("lucca", a, "confirmation", "t")
    assert demo.delete_all("lucca") == 2
    assert repo.list_mock_reservations("lucca") == [] and repo.messages_for("lucca", a) == []
    assert demo.load_state("lucca", b) == {}
    assert repo.get_reservation("lucca", "real-1").token == real.token
    with pytest.raises(demo.DemoError):
        demo.delete("lucca", "real-1")


def test_whatsapp_only_after_check_in_form(mails, monkeypatch):
    """Zoals in het echt: geen WhatsApp of sms tot de gast zijn gsm-nummer in het check-in-formulier invult."""
    from hotel_checkin.checkin import service
    from hotel_checkin.core.models import Channel, SendResult
    from hotel_checkin.messaging import sms

    texts = []
    monkeypatch.setattr(sms, "send_sms", lambda h, to, text, **k: (texts.append(to), SendResult(Channel.SMS, to, True))[1])
    rid = _new(phone="+32470112233")["id"]
    demo.run_step("lucca", rid, "confirmation", "t")
    v = demo.run_step("lucca", rid, "reminder", "t")
    assert texts == [] and not v["phone_consent"]
    token = repo.get_reservation("lucca", rid).token
    ok, _ = service.submit(token, {"email": "anna@example.com", "phone": "+32470112233", "language": "nl"})
    assert ok
    for step in ("pay_request", "salto_pin", "pms_sync", "access_code"):
        v = demo.run_step("lucca", rid, step, "t")
    assert "+32470112233" in texts and v["phone_consent"]


def test_robot_runs_due_steps_and_records_blocked(mails, monkeypatch):
    """De robot (timer van de berichten) voert elke stap uit waarvan het geplande tijdstip bereikt is; de knop dient
    alleen om sneller te gaan. Een stap die niet kan (kamer niet betaald) blijft staan tot het wel kan."""
    from datetime import date, datetime

    rid = _new(pay_state="unpaid", arrival=(clock.today("lucca") + timedelta(days=1)).isoformat(),
               departure=(clock.today("lucca") + timedelta(days=3)).isoformat())["id"]
    # aankomst morgen: alles tot en met de code-mail ligt al voorbij (late boeking: elke stap een minuut later)
    real_now = datetime.now(clock.tz("lucca"))
    monkeypatch.setattr(demo, "datetime", type("D", (datetime,), {"now": classmethod(lambda c, tz=None: real_now + timedelta(minutes=30))}))
    n = demo.run_due("lucca")
    v = demo.view("lucca", repo.get_reservation("lucca", rid))
    assert n >= 3 and v["next"] == "salto_pin"
    assert all(s["by"] == demo.ROBOT for s in v["steps"][1:4])
    assert v["blocked"]["code"] == "unpaid_pin" and v["blocked"]["by"] == demo.ROBOT
    demo.simulate_payment("lucca", rid, "t", via="button")
    assert demo.view("lucca", repo.get_reservation("lucca", rid))["blocked"] is None
    demo.run_due("lucca")
    v = demo.view("lucca", repo.get_reservation("lucca", rid))
    assert v["pins"] and v["steps"][4]["by"] == demo.ROBOT
    # de aankomst (morgen) is nog niet bereikt: daar stopt de robot
    assert v["next"] == "arrival"
    assert date.fromisoformat(v["arrival"]) > clock.today("lucca")


def test_api_errors_have_codes(mails):
    rid = _new()["id"]
    status, data = demo.api("lucca", "POST", "step", {"id": rid, "step": "access_code"}, "t")
    assert status == 400 and data["code"] == "next_first" and data["p"]["step"] == "confirmation"


def test_invoice_later_needs_no_payment(mails):
    rid = _new(pay_state="invoice")["id"]
    for step in ("confirmation", "reminder", "pay_request", "salto_pin"):
        v = demo.run_step("lucca", rid, step, "t")
    assert v["steps"][3]["state"] == "skipped" and v["pins"] and v["invoice_later"]
    v = demo.run_step("lucca", rid, "pms_sync", "t")
    v = demo.run_step("lucca", rid, "access_code", "t")
    assert any("factuur wordt achteraf opgestuurd" in m["body"]["content"] for m in mails)
