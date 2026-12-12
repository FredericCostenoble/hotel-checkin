"""Bouwblok 6: Salto KS via de KS Connect API. Alleen praten met Salto, geen beslissingen.

Per boeking (zie processes/grant_access.py, dat deze functies combineert):
  1. gebruiker aanmaken                      create_user
  2. access group met deuren en periode      create_access_group, add_locks, add_time_schedule
  3. gebruiker in de group, pincode          add_user_to_group, create_pin
Opruimen na vertrek of bij annulering: delete_user, delete_access_group.

Instellingen per hotel (core/config.py, hotel_setting):
  Key Vault: <hotel>-salto-client-id, -client-secret, -username, -password (systeemgebruiker)
  Hotelbestand [salto]: omgeving ("accept" of "productie": kiest de standaardadressen), identity_url en
  api_url (alleen nodig om de standaard van de omgeving te overschrijven), site_id, guest_role_id (leeg =
  eerste rol met "guest"/"gast" in de naam), lock_ids van gemeenschappelijke deuren en per kamer in
  [salto.rooms], otp_veld (naam van het OTP-veld bij op afstand openen).
  Van accept naar productie: andere omgeving, site_id en aanmeldgegevens; de code blijft dezelfde.
Documentatie en links: projectnotitie claude/salto-ks-connect.md en docs/salto-onboarding.md.

Setup in de codespace (toont deuren en rollen om de kamers te koppelen):
    python -m hotel_checkin.access.salto lucca
Volledige acceptatietest (verbinding, site, deuren, proefcode): processes/salto_acceptance.py.
"""

from __future__ import annotations

import sys
import time
from datetime import datetime

import httpx

from hotel_checkin.core import clients
from hotel_checkin.core.config import hotel_setting
from hotel_checkin.core.hotels import load_hotel

# Standaardadressen per omgeving van Salto KS. Accept = testomgeving (developer kit, app-accept.saltoks.com).
# Productie: het API-adres is nog niet bevestigd door Salto; tot dan moet [salto] api_url ingevuld zijn.
ENVIRONMENTS = {
    "accept": {"identity_url": "https://identity-acc.eu.my-clay.com",
               "api_url": "https://clp-accept-user.my-clay.com"},
    "productie": {"identity_url": "https://identity.eu.my-clay.com", "api_url": ""},
}
DEFAULT_ENVIRONMENT = "accept"
DEFAULT_IDENTITY_URL = ENVIRONMENTS["accept"]["identity_url"]
DEFAULT_API_URL = ENVIRONMENTS["accept"]["api_url"]
DEFAULT_OTP_FIELD = "otp"  # veldnaam staat niet in de gids; na te kijken met Salto (accept vraagt een OTP)

_tokens: dict[tuple, tuple[str, float]] = {}  # (hotel, identity, gebruiker) -> (token, vervalt op)


class SaltoError(RuntimeError):
    pass


def configured(hotel_id: str) -> bool:
    """Is Salto ingesteld voor dit hotel (site en aanmeldgegevens)?"""
    return bool(hotel_setting(hotel_id, "SALTO_SITE_ID", required=False, shared=False)
                and hotel_setting(hotel_id, "SALTO_USERNAME", required=False, shared=False))


def _setting(hotel_id: str, name: str, default: str | None = None) -> str:
    return hotel_setting(hotel_id, name, default=default, shared=False)


def environment(hotel_id: str) -> str:
    """Omgeving bij Salto: [salto] omgeving, "accept" (standaard) of "productie"."""
    env = (_setting(hotel_id, "SALTO_OMGEVING", DEFAULT_ENVIRONMENT) or DEFAULT_ENVIRONMENT).strip().lower()
    env = {"acc": "accept", "acceptance": "accept", "test": "accept", "prd": "productie",
           "production": "productie", "prod": "productie"}.get(env, env)
    if env not in ENVIRONMENTS:
        raise SaltoError(f"Onbekende Salto-omgeving '{env}': kies accept of productie ([salto] omgeving)")
    return env


def urls(hotel_id: str) -> tuple[str, str]:
    """(identity_url, api_url): een eigen adres in de instellingen wint, anders dat van de omgeving."""
    env = ENVIRONMENTS[environment(hotel_id)]
    identity = _setting(hotel_id, "SALTO_IDENTITY_URL", "") or env["identity_url"]
    api = _setting(hotel_id, "SALTO_API_URL", "") or env["api_url"]
    if not api:
        raise SaltoError(f"Geen API-adres voor Salto-omgeving {environment(hotel_id)}: vul [salto] api_url in")
    return identity.rstrip("/"), api.rstrip("/")


def _token_key(hotel_id: str) -> tuple:
    return (hotel_id, urls(hotel_id)[0], _setting(hotel_id, "SALTO_USERNAME", ""))


def _token(hotel_id: str, client: httpx.Client) -> str:
    key = _token_key(hotel_id)
    cached = _tokens.get(key)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    url = urls(hotel_id)[0] + "/connect/token"
    r = client.post(url, data={
        "grant_type": "password", "scope": "user_api.full_access",
        "username": _setting(hotel_id, "SALTO_USERNAME"), "password": _setting(hotel_id, "SALTO_PASSWORD"),
    }, auth=(_setting(hotel_id, "SALTO_CLIENT_ID"), _setting(hotel_id, "SALTO_CLIENT_SECRET")))
    if r.status_code != 200:
        raise SaltoError(f"Aanmelden bij Salto mislukt: {r.status_code} {r.text[:300]}")
    data = r.json()
    _tokens[key] = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
    return data["access_token"]


def _call(hotel_id: str, method: str, path: str, json: dict | None = None,
          client: httpx.Client | None = None):
    """Oproep naar de API van de site. path zonder site, bv. "/v1.2/sites/{site}/users".
    Een 401 (token ingetrokken of verlopen) haalt één keer een nieuw token en probeert opnieuw."""
    http = client or clients.http()
    if "{site}" in path:
        path_url = path.replace("{site}", _setting(hotel_id, "SALTO_SITE_ID"))
    else:
        path_url = path
    url = urls(hotel_id)[1] + path_url
    r = http.request(method, url, json=json, headers={"Authorization": f"Bearer {_token(hotel_id, http)}"})
    if r.status_code == 401:
        _tokens.pop(_token_key(hotel_id), None)
        r = http.request(method, url, json=json, headers={"Authorization": f"Bearer {_token(hotel_id, http)}"})
    if r.status_code >= 400:
        raise SaltoError(f"Salto {method} {path}: {r.status_code} {r.text[:300]}")
    if not r.content:
        return None
    try:
        return r.json()
    except ValueError:
        return r.text.strip().strip('"')


# ---------------------------------------------------------------- gebruikers en pincodes


def guest_role_id(hotel_id: str, client: httpx.Client | None = None) -> str:
    """Rol voor gasten: [salto] guest_role_id, anders de eerste rol met guest/gast in de naam."""
    own = hotel_setting(hotel_id, "SALTO_GUEST_ROLE_ID", required=False, shared=False)
    if own:
        return own
    roles = _call(hotel_id, "GET", "/v1.2/sites/{site}/roles", client=client)
    for role in (roles or {}).get("items", roles if isinstance(roles, list) else []):
        if any(w in str(role.get("name", "")).lower() for w in ("guest", "gast")):
            return role["id"]
    raise SaltoError("Geen gastenrol gevonden: vul [salto] guest_role_id in")


def create_user(hotel_id: str, first_name: str, last_name: str, alias: str,
                client: httpx.Client | None = None) -> str:
    """Nieuwe gebruiker op de site (zonder e-mail: Salto stuurt dan geen uitnodiging). Geeft het id."""
    body = {"first_name": first_name or "-", "last_name": last_name or "-", "alias": alias,
            "role_ids": [guest_role_id(hotel_id, client)], "use_pin": True}
    return _call(hotel_id, "POST", "/v1.2/sites/{site}/users", body, client)["id"]


def create_pin(hotel_id: str, user_id: str, expiry: datetime | None, client: httpx.Client | None = None) -> str:
    """Laat Salto een pincode maken voor deze gebruiker; geeft de pincode terug."""
    body = {"expiry_date": expiry.strftime("%Y-%m-%dT%H:%M:%S") if expiry else None}
    pin = _call(hotel_id, "PUT", f"/v1.2/sites/{{site}}/users/{user_id}/pin", body, client)
    if isinstance(pin, dict):  # voor het geval Salto een object teruggeeft
        pin = pin.get("pin") or pin.get("value") or ""
    if not pin:
        raise SaltoError("Salto gaf geen pincode terug")
    return str(pin)


def set_custom_pin(hotel_id: str, user_id: str, pin: str, expiry: datetime | None,
                   client: httpx.Client | None = None) -> str:
    """Eigen gekozen pincode (4 tot 6 cijfers) voor deze gebruiker; alleen met Custom Pin (Salto KS Pro).
    Veldnaam "pin" volgens de specificatie van PUT .../pin/custom; na te kijken met de developer kit."""
    body = {"pin": pin, "expiry_date": expiry.strftime("%Y-%m-%dT%H:%M:%S") if expiry else None}
    _call(hotel_id, "PUT", f"/v1.2/sites/{{site}}/users/{user_id}/pin/custom", body, client)
    return pin


def count_users(hotel_id: str, client: httpx.Client | None = None) -> int:
    """Aantal gebruikers op de site (ook personeel). Het abonnement heeft een maximum (bv. 150)."""
    data = _call(hotel_id, "GET", "/v1.2/sites/{site}/users?$count=true&$top=1", client=client) or {}
    if isinstance(data, dict):
        for key in ("count", "@odata.count", "total", "total_count"):
            if isinstance(data.get(key), int):
                return data[key]
        items = data.get("items") or data.get("value") or []
    else:
        items = data
    # Geen totaal in het antwoord: alles ophalen en tellen
    data = _call(hotel_id, "GET", "/v1.2/sites/{site}/users", client=client) or {}
    items = data.get("items", data.get("value", [])) if isinstance(data, dict) else data
    return len(items)


def delete_user(hotel_id: str, user_id: str, client: httpx.Client | None = None) -> None:
    _call(hotel_id, "DELETE", f"/v1.2/sites/{{site}}/users/{user_id}", client=client)


# ---------------------------------------------------------------- access groups


def create_access_group(hotel_id: str, name: str, client: httpx.Client | None = None) -> str:
    return _call(hotel_id, "POST", "/v1.2/sites/{site}/access_groups", {"customer_reference": name}, client)["id"]


def add_locks(hotel_id: str, group_id: str, lock_ids: list[str], client: httpx.Client | None = None) -> None:
    for lock_id in lock_ids:
        _call(hotel_id, "POST", f"/v1.2/sites/{{site}}/access_groups/{group_id}/locks", {"lock_id": lock_id}, client)


def _schedule(valid_from: datetime, valid_until: datetime) -> dict:
    body = {d: True for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")}
    return body | {"start_time": "00:00", "end_time": "23:59",
                   "start_date": valid_from.strftime("%Y-%m-%dT%H:%M:%S"),
                   "end_date": valid_until.strftime("%Y-%m-%dT%H:%M:%S")}


def add_time_schedule(hotel_id: str, group_id: str, valid_from: datetime, valid_until: datetime,
                      client: httpx.Client | None = None) -> str | None:
    """Elke dag, de hele dag, tussen check-in en check-out (datum met uur). Geeft het id van het schema."""
    data = _call(hotel_id, "POST", f"/v1.1/sites/{{site}}/access_groups/{group_id}/time_schedules",
                 _schedule(valid_from, valid_until), client)
    return data.get("id") if isinstance(data, dict) else None


def update_time_schedule(hotel_id: str, group_id: str, schedule_id: str, valid_from: datetime,
                         valid_until: datetime, client: httpx.Client | None = None) -> None:
    """Andere periode (verblijf verlengd of verschoven)."""
    _call(hotel_id, "PATCH", f"/v1.1/sites/{{site}}/access_groups/{group_id}/time_schedules/{schedule_id}",
          _schedule(valid_from, valid_until), client)


def change_locks(hotel_id: str, group_id: str, add: list[str], remove: list[str],
                 client: httpx.Client | None = None) -> None:
    """Deuren van de access group wisselen (andere kamer): zelfde gebruiker, zelfde pincode."""
    _call(hotel_id, "PATCH", f"/v1.2/sites/{{site}}/access_groups/{group_id}/locks",
          {"add_ids": add, "remove_ids": remove}, client)


def add_user_to_group(hotel_id: str, group_id: str, user_id: str, client: httpx.Client | None = None) -> None:
    _call(hotel_id, "POST", f"/v1.2/sites/{{site}}/access_groups/{group_id}/users", {"user_id": user_id}, client)


def delete_access_group(hotel_id: str, group_id: str, client: httpx.Client | None = None) -> None:
    _call(hotel_id, "DELETE", f"/v1.2/sites/{{site}}/access_groups/{group_id}", client=client)


# ---------------------------------------------------------------- deuren


def list_locks(hotel_id: str, client: httpx.Client | None = None) -> list[dict]:
    return _items(_call(hotel_id, "GET", "/v1.2/sites/{site}/locks", client=client))


def open_lock(hotel_id: str, lock_id: str, otp: str | None = None, client: httpx.Client | None = None) -> None:
    """Deur op afstand openen (slot online via een IQ). Het slot gaat binnen enkele seconden open en sluit
    vanzelf weer. De opener is de systeemgebruiker: wie welke deur mag openen, beslist het proces.
    otp: eenmalige code van de IQ, nodig in accept en bij IQ's die nog een OTP vragen (veldnaam [salto] otp_veld)."""
    body = {"locked_state": "unlocked"}
    if otp:
        body[_setting(hotel_id, "SALTO_OTP_VELD", DEFAULT_OTP_FIELD) or DEFAULT_OTP_FIELD] = otp
    _call(hotel_id, "PATCH", f"/v1.2/sites/{{site}}/locks/{lock_id}/locking", body, client)


def lock_status(hotel_id: str, lock_id: str, client: httpx.Client | None = None) -> dict:
    """Toestand van een slot: online (bereikbaar via de IQ), locked (vergrendeld) en battery (batterij, zoals Salto
    ze noemt, bv. fresh of low). None = Salto gaf het niet mee. Salto weet niet of de deur zelf open staat."""
    data = _call(hotel_id, "GET", f"/v1.2/sites/{{site}}/locks/{lock_id}", client=client) or {}
    state = str(data.get("locked_state") or "").lower()
    online = data.get("online", data.get("is_online"))
    return {"online": bool(online) if online is not None else None,
            "locked": True if state == "locked" else False if state == "unlocked" else None,
            "battery": str(data.get("battery_level") or data.get("battery_status") or "") or None}


def _items(data) -> list[dict]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("items") or data.get("value") or []
    return []


def list_sites(hotel_id: str, client: httpx.Client | None = None) -> list[dict]:
    """Sites waar de systeemgebruiker toegang toe heeft (om site_id te vinden en na te kijken)."""
    return _items(_call(hotel_id, "GET", "/v1.2/sites", client=client))


def list_iqs(hotel_id: str, client: httpx.Client | None = None) -> list[dict]:
    """IQ's (gateways) van de site, met hun toestand zoals Salto ze geeft."""
    return _items(_call(hotel_id, "GET", "/v1.2/sites/{site}/iqs", client=client))


def list_roles(hotel_id: str, client: httpx.Client | None = None) -> list[dict]:
    return _items(_call(hotel_id, "GET", "/v1.2/sites/{site}/roles", client=client))


def common_lock_ids(hotel_id: str) -> list[str]:
    """Gemeenschappelijke deuren (voordeur en dergelijke), [salto] common_lock_ids."""
    return list(load_hotel(hotel_id).get("salto", {}).get("common_lock_ids", []))


def lock_ids_for(hotel_id: str, rooms: list[str], common: bool = True) -> list[str]:
    """Deuren voor deze kamers: gemeenschappelijke deuren ([salto] common_lock_ids, niet als
    common=False) plus per kamer ([salto.rooms] "12" = "lock-id"). Fout als een kamer niet gekoppeld is."""
    cfg = load_hotel(hotel_id).get("salto", {})
    rooms_map = {str(k): v for k, v in cfg.get("rooms", {}).items()}
    missing = [r for r in rooms if r not in rooms_map]
    if missing:
        raise SaltoError(f"Kamer(s) {', '.join(missing)} niet gekoppeld aan een Salto-deur ([salto.rooms])")
    ids = list(cfg.get("common_lock_ids", [])) if common else []
    for r in rooms:
        v = rooms_map[r]
        ids += v if isinstance(v, list) else [v]
    return list(dict.fromkeys(ids))


if __name__ == "__main__":
    hotel = sys.argv[1] if len(sys.argv) > 1 else "lucca"
    for lock in list_locks(hotel):
        print(f"{lock.get('id')}  {lock.get('customer_reference') or lock.get('name')}")
    for role in list_roles(hotel):
        print(f"rol {role.get('id')}  {role.get('name')}")
