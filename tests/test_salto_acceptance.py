"""Salto: omgeving accept/productie, nieuw token na 401, OTP bij openen, en het acceptatiescript."""

import json

import httpx
import pytest

from hotel_checkin.access import salto
from hotel_checkin.core import clients
from hotel_checkin.guests import repository as repo
from hotel_checkin.processes import grant_access, salto_acceptance

BASE = {"SALTO_SITE_ID": "site1", "SALTO_USERNAME": "robot@hotel", "SALTO_PASSWORD": "pw",
        "SALTO_CLIENT_ID": "cid", "SALTO_CLIENT_SECRET": "sec", "SALTO_GUEST_ROLE_ID": "role-guest"}
HOTEL = {"salto": {"common_lock_ids": ["front"], "rooms": {"12": "lock12"}},
         "receptie": {"van": "14:00"}, "checkout": {"tot": "11:00"}}


@pytest.fixture
def settings(monkeypatch):
    values = dict(BASE)
    repo.use_memory_store()
    salto._tokens.clear()

    def fake_setting(h, n, default=None, required=True, shared=True):
        return values.get(n, default)

    for mod in (salto, salto_acceptance):
        monkeypatch.setattr(mod, "hotel_setting", fake_setting)
        monkeypatch.setattr(mod, "load_hotel", lambda h: HOTEL)
    monkeypatch.setattr(grant_access, "load_hotel", lambda h: HOTEL)
    monkeypatch.setattr(grant_access, "max_users", lambda h: None)
    monkeypatch.setattr(grant_access, "pin_length", lambda h: None)
    return values


def api(calls, tokens=("tok",), reject_first=False):
    issued = list(tokens)
    state = {"rejected": False}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content and not req.url.path.endswith("/token") else None
        calls.append((req.method, str(req.url), body))
        if req.url.path.endswith("/connect/token"):
            return httpx.Response(200, json={"access_token": issued.pop(0) if len(issued) > 1 else issued[0],
                                             "expires_in": 3600})
        if reject_first and not state["rejected"]:
            state["rejected"] = True
            return httpx.Response(401)
        p = req.url.path
        if p == "/v1.2/sites":
            return httpx.Response(200, json={"items": [{"id": "site1", "customer_reference": "Lucca accept"}]})
        if p.endswith("/iqs"):
            return httpx.Response(200, json={"items": [{"id": "iq1", "online": True}]})
        if p.endswith("/locks") and req.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "front", "customer_reference": "Voordeur"},
                                                       {"id": "lock12", "customer_reference": "Kamer 12"}]})
        if p.endswith("/roles"):
            return httpx.Response(200, json={"items": [{"id": "role-guest", "name": "Guest"}]})
        if req.method == "POST" and p.endswith("/users") and "/access_groups/" not in p:
            return httpx.Response(200, json={"id": "user1"})
        if req.method == "POST" and p.endswith("/access_groups"):
            return httpx.Response(200, json={"id": f"group{len(calls)}"})
        if req.method == "PUT" and p.endswith("/pin"):
            return httpx.Response(200, json="4829")
        return httpx.Response(200, json={})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_accept_is_default_environment(settings):
    assert salto.environment("lucca") == "accept"
    assert salto.urls("lucca") == ("https://identity-acc.eu.my-clay.com", "https://clp-accept-user.my-clay.com")


def test_production_needs_api_url(settings):
    settings["SALTO_OMGEVING"] = "productie"
    with pytest.raises(salto.SaltoError, match="api_url"):
        salto.urls("lucca")
    settings["SALTO_API_URL"] = "https://api.example/"
    assert salto.urls("lucca") == ("https://identity.eu.my-clay.com", "https://api.example")


def test_unknown_environment(settings):
    settings["SALTO_OMGEVING"] = "staging"
    with pytest.raises(salto.SaltoError, match="staging"):
        salto.environment("lucca")


def test_new_token_after_401(settings):
    calls = []
    client = api(calls, tokens=("old", "new"), reject_first=True)
    salto.list_locks("lucca", client)
    assert [c[0] for c in calls] == ["POST", "GET", "POST", "GET"]


def test_open_lock_with_otp(settings):
    calls = []
    salto.open_lock("lucca", "lock12", otp="123456", client=api(calls))
    assert calls[-1][2] == {"locked_state": "unlocked", "otp": "123456"}
    settings["SALTO_OTP_VELD"] = "one_time_password"
    salto.open_lock("lucca", "lock12", otp="654321", client=api(calls))
    assert calls[-1][2] == {"locked_state": "unlocked", "one_time_password": "654321"}
    salto.open_lock("lucca", "lock12", client=api(calls))
    assert calls[-1][2] == {"locked_state": "unlocked"}


def test_check_reports_everything(settings, monkeypatch):
    calls, lines = [], []
    client = api(calls)
    monkeypatch.setattr(clients, "http", lambda: client)
    assert salto_acceptance.check("lucca", out=lines.append)
    text = "\n".join(lines)
    assert "Omgeving accept" in text and "Kamer 12" in text and "Gastenrol: role-guest" in text
    assert "pw" not in text and "sec" not in text  # geen geheimen in de uitvoer


def test_check_flags_unknown_door(settings, monkeypatch):
    calls, lines = [], []
    client = api(calls)
    monkeypatch.setattr(clients, "http", lambda: client)
    monkeypatch.setattr(salto_acceptance, "load_hotel", lambda h: {"salto": {"rooms": {"14": "lock14"}}})
    assert not salto_acceptance.check("lucca", out=lines.append)
    assert any("lock14" in x and "FOUT" in x for x in lines)


def test_check_without_credentials(settings):
    del settings["SALTO_PASSWORD"]
    lines = []
    assert not salto_acceptance.check("lucca", out=lines.append)
    assert "SALTO_PASSWORD" in lines[-1]


def test_trial_creates_and_cleans_up(settings, monkeypatch):
    calls = []
    client = api(calls)
    monkeypatch.setattr(clients, "http", lambda: client)
    code = salto_acceptance.trial("lucca", "12", open_door=True, otp="111222", out=lambda s: None)
    assert code["pin"] == "4829"
    methods = [(m, u.split("/sites/site1")[-1]) for m, u, _ in calls if "/token" not in u]
    assert ("PATCH", "/locks/lock12/locking") in methods
    assert sum(1 for m, _ in methods if m == "DELETE") == 3  # twee access groups en de gebruiker


def test_trial_refused_in_production(settings, capsys):
    settings["SALTO_OMGEVING"] = "productie"
    settings["SALTO_API_URL"] = "https://api.example"
    assert salto_acceptance.main(["lucca", "--proef", "12"]) == 2
