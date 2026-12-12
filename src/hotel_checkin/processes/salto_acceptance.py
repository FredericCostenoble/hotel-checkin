"""Proces: de koppeling met Salto KS nakijken, stap voor stap (voor de onboarding met Salto in accept).

Gebruik in de codespace (aanmeldgegevens als omgevingsvariabelen of in Key Vault, zie access/salto.py):
    python -m hotel_checkin.processes.salto_acceptance lucca
        1. omgeving en adressen (geen geheimen)
        2. aanmelden (token)
        3. sites van de systeemgebruiker; staat [salto] site_id erbij?
        4. IQ's, deuren en rollen van de site; zijn alle deuren uit [salto.rooms] en common_lock_ids bekend?
    python -m hotel_checkin.processes.salto_acceptance lucca --proef 12 [--open] [--otp 123456] [--houden]
        5. proefcode voor kamer 12 zoals de robot ze maakt (gebruiker, access groups, periode, pincode)
           voor een testgast vandaag tot morgen; met --open ook de kamerdeur op afstand openen;
           daarna alles weer opruimen (niet met --houden: dan blijft de code staan om aan het slot te testen).

Weigert in de Salto-omgeving productie, tenzij --productie (dan maakt het een echte code op het hotel).
Schrijft niets in Lighthouse en stuurt geen berichten.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date, timedelta

from hotel_checkin.access import salto
from hotel_checkin.core import clients
from hotel_checkin.core.config import hotel_setting
from hotel_checkin.core.hotels import load_hotel

Print = Callable[[str], None]


def _name(item: dict) -> str:
    return str(item.get("customer_reference") or item.get("name") or item.get("alias") or "")


def _extra(item: dict, keys: tuple[str, ...]) -> str:
    """Velden die helpen om een toestel te herkennen (device id, MAC, serienummer, online, batterij)."""
    return "  ".join(f"{k}={item[k]}" for k in keys if item.get(k) not in (None, ""))


LOCK_KEYS = ("device_id", "mac_address", "mac", "serial_number", "online", "is_online", "battery_level",
             "locked_state", "iq_id")
IQ_KEYS = ("mac_address", "serial_number", "online", "is_online", "state", "firmware_version", "activation_code")


def check(hotel_id: str, out: Print = print) -> bool:
    """Stappen 1 tot 4. Geeft True als alles klopt."""
    ok = True
    env = salto.environment(hotel_id)
    identity, api = salto.urls(hotel_id)
    site_id = hotel_setting(hotel_id, "SALTO_SITE_ID", required=False, shared=False) or ""
    out(f"1. Omgeving {env}: identity {identity}, API {api}, site_id {site_id or '(leeg)'}")

    missing = [n for n in ("SALTO_CLIENT_ID", "SALTO_CLIENT_SECRET", "SALTO_USERNAME", "SALTO_PASSWORD")
               if not hotel_setting(hotel_id, n, required=False, shared=False)]
    if missing:
        out(f"   FOUT: aanmeldgegevens ontbreken: {', '.join(missing)} (Key Vault {hotel_id}-salto-...)")
        return False
    http = clients.http()
    try:
        salto._token(hotel_id, http)
        out("2. Aanmelden bij Salto: ok")
    except salto.SaltoError as exc:
        out(f"2. FOUT: {exc}")
        return False

    sites = salto.list_sites(hotel_id, http)
    out(f"3. Sites van de systeemgebruiker: {len(sites)}")
    for s in sites:
        out(f"   {s.get('id')}  {_name(s)}")
    if not site_id:
        out("   FOUT: vul [salto] site_id in (of Key Vault {hotel}-salto-site-id) met een id hierboven")
        return False
    if sites and site_id not in {str(s.get("id")) for s in sites}:
        out(f"   FOUT: site_id {site_id} staat niet in de lijst (andere omgeving of geen rechten?)")
        ok = False

    try:
        iqs = salto.list_iqs(hotel_id, http)
        out(f"4a. IQ's: {len(iqs)}")
        for iq in iqs:
            out(f"   {iq.get('id')}  {_name(iq)}  {_extra(iq, IQ_KEYS)}")
    except salto.SaltoError as exc:
        out(f"4a. IQ's niet op te vragen: {exc}")

    locks = salto.list_locks(hotel_id, http)
    out(f"4b. Deuren: {len(locks)}")
    for lock in locks:
        out(f"   {lock.get('id')}  {_name(lock)}  {_extra(lock, LOCK_KEYS)}")
    known = {str(lock.get("id")) for lock in locks}
    cfg = load_hotel(hotel_id).get("salto", {})
    wanted: dict[str, str] = {lid: "gemeenschappelijk" for lid in cfg.get("common_lock_ids", [])}
    for room, v in cfg.get("rooms", {}).items():
        for lid in v if isinstance(v, list) else [v]:
            wanted[lid] = f"kamer {room}"
    unknown = {lid: what for lid, what in wanted.items() if lid not in known}
    if not wanted:
        out("   Nog geen deuren gekoppeld: vul [salto] common_lock_ids en [salto.rooms] in met de ids hierboven")
    for lid, what in unknown.items():
        out(f"   FOUT: deur {lid} ({what}) bestaat niet op deze site")
        ok = False

    roles = salto.list_roles(hotel_id, http)
    out(f"4c. Rollen: {len(roles)}")
    for role in roles:
        out(f"   {role.get('id')}  {_name(role)}")
    try:
        out(f"   Gastenrol: {salto.guest_role_id(hotel_id, http)}")
    except salto.SaltoError as exc:
        out(f"   FOUT: {exc}")
        ok = False
    return ok


def trial(hotel_id: str, room: str, open_door: bool = False, otp: str | None = None, keep: bool = False,
          out: Print = print) -> dict:
    """Stap 5: een proefcode voor één kamer, met dezelfde code als de robot (grant_access), voor een
    testgast die niet bewaard wordt. Geeft de code terug (met de ids bij Salto)."""
    from hotel_checkin.core.models import Guest, Reservation
    from hotel_checkin.guests import repository as guests
    from hotel_checkin.processes import grant_access

    guests.use_memory_store()  # de proefreservatie komt niet in de echte tabel
    r = Reservation(hotel_id, "salto-proef", Guest("Salto", "Proef"), date.today(), date.today() + timedelta(days=1),
                    rooms=[room], booking_number="PROEF")
    valid_from, valid_until = grant_access.period(hotel_id, r)
    out(f"5. Proefcode kamer {room}, geldig {valid_from:%d/%m %H:%M} tot {valid_until:%d/%m %H:%M}")
    code = grant_access.grant(hotel_id, r)[0]
    out(f"   Pincode {code['pin']} (gebruiker {code['user_id']}, access group {code['group_id']}, "
        f"voordeur {code.get('front_group_id') or '-'})")
    try:
        if open_door:
            for lock_id in salto.lock_ids_for(hotel_id, [room], common=False):
                salto.open_lock(hotel_id, lock_id, otp=otp)
                out(f"   Deur {lock_id} op afstand geopend")
    finally:
        if keep:
            out("   Code blijft staan (--houden). Opruimen: zelfde commando met --opruimen "
                f"{code['user_id']},{code['group_id']},{code.get('front_group_id') or ''}")
        else:
            grant_access.revoke(hotel_id, r)
            out("   Opgeruimd: gebruiker en access groups verwijderd")
    return code


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Koppeling met Salto KS nakijken")
    p.add_argument("hotel", nargs="?", default="lucca")
    p.add_argument("--proef", metavar="KAMER", help="proefcode maken voor deze kamer")
    p.add_argument("--open", action="store_true", help="met --proef: kamerdeur ook op afstand openen")
    p.add_argument("--otp", help="eenmalige code van de IQ voor op afstand openen (accept)")
    p.add_argument("--houden", action="store_true", help="met --proef: code niet opruimen")
    p.add_argument("--opruimen", metavar="USER,GROUP[,GROUP]", help="ids van een bewaarde proefcode verwijderen")
    p.add_argument("--productie", action="store_true", help="ook toelaten in de Salto-omgeving productie")
    a = p.parse_args(argv)

    if salto.environment(a.hotel) == "productie" and (a.proef or a.opruimen) and not a.productie:
        print("Salto-omgeving is productie: proefcodes alleen met --productie")
        return 2
    if a.opruimen:
        from hotel_checkin.processes import grant_access

        user, group, *front = [x or None for x in a.opruimen.split(",")]
        grant_access._cleanup(a.hotel, user, group, front[0] if front else None)
        print("Opgeruimd")
        return 0
    ok = check(a.hotel)
    if a.proef and ok:
        trial(a.hotel, a.proef, open_door=a.open, otp=a.otp, keep=a.houden)
    print("Alles in orde" if ok else "Er zijn fouten, zie hierboven")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
