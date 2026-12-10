"""Bescherming van gasten buiten productie.

APP_ENV bepaalt de omgeving: "prd" (productie), "tst" (test in Azure) of "dev" (codespace, standaard).
Buiten "prd" gaat geen enkel bericht naar een echte gast: alles wordt omgeleid naar het testadres
(mails) of testnummer (sms en WhatsApp) van het hotel. De oorspronkelijke ontvanger staat in het
onderwerp of vooraan in de tekst.

Het testadres en testnummer staan alleen in de instellingen van het hotel (monitor, tabblad Hotel,
sectie [test], standaard uit config/hotels/<hotel_id>.toml). Leeg = er wordt niets verstuurd.
Er is geen testadres per omgeving meer.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar

# Testpagina met mock-reservaties (processes/demo.py, alleen buiten PRD): daar gaan de berichten wel naar het adres
# en nummer dat op de testpagina ingegeven werd, niet naar het testadres van het hotel.
_DIRECT: ContextVar[bool] = ContextVar("direct_delivery", default=False)


def environment() -> str:
    return (os.environ.get("APP_ENV") or "dev").strip().lower()


def is_production() -> bool:
    return environment() == "prd"


def direct_active() -> bool:
    """Loopt er nu een stap van een mock-reservatie (testpagina)? Nooit in PRD."""
    return _DIRECT.get() and not is_production()


@contextmanager
def direct_delivery():
    """Alleen voor de testpagina (processes/demo.py): berichten gaan naar het ingegeven adres en nummer van de
    mock-reservatie, niet naar het testadres. Kan niet in PRD."""
    if is_production():
        raise RuntimeError("direct_delivery bestaat niet in PRD")
    token = _DIRECT.set(True)
    try:
        yield
    finally:
        _DIRECT.reset(token)


def is_test_guest(hotel_id: str, first_name: str | None, last_name: str | None) -> bool:
    """Reservatie van een testgast van het hotel ([test] guest_names, bv. "meersseman"): daarop mag
    de robot ook buiten PRD in Lighthouse schrijven, om te oefenen."""
    from hotel_checkin.core.hotels import load_hotel

    names = load_hotel(hotel_id).get("test", {}).get("guest_names") or []
    full = f"{first_name or ''} {last_name or ''}".lower()
    return any(n.strip().lower() and n.strip().lower() in full.split() for n in names)


def may_write_pms(hotel_id: str, first_name: str | None, last_name: str | None) -> bool:
    """Mag de robot iets in Lighthouse schrijven voor deze reservatie? In PRD wel, daarbuiten alleen
    op reservaties van een testgast. TST mag de echte reservaties alleen lezen. Nooit als de zelftest
    van Lighthouse een probleem vond (processes/pms_health.py): dan alleen lezen tot het opgelost is."""
    from hotel_checkin.processes import pms_health

    if pms_health.blocked(hotel_id):
        return False
    return is_production() or is_test_guest(hotel_id, first_name, last_name)


def test_addresses(kind: str, hotel_id: str | None = None) -> list[str]:
    """Testadressen (kind "email") of testnummers ("phone") uit de instellingen van het hotel ([test] email en
    phone): een lijst, of één waarde (ook met komma's gescheiden)."""
    if not hotel_id:
        return []
    from hotel_checkin.core.hotels import load_hotel

    value = load_hotel(hotel_id).get("test", {}).get("email" if kind == "email" else "phone") or []
    items = value if isinstance(value, list) else str(value).split(",")
    return [str(x).strip() for x in items if str(x).strip()]


def test_address(kind: str, hotel_id: str | None = None) -> str | None:
    """Waar een testbericht naartoe gaat: alle testadressen voor mail (met komma's, de mailbouwsteen stuurt naar
    elk), het eerste testnummer voor sms en WhatsApp (één bericht, één status bij Twilio). None = niets."""
    items = test_addresses(kind, hotel_id)
    if not items:
        return None
    return ", ".join(items) if kind == "email" else items[0]


def route(kind: str, to: str, hotel_id: str | None = None) -> tuple[str | None, str]:
    """Geeft (echte ontvanger, voorvoegsel) terug. kind: "email" of "phone".

    In productie: (to, ""). Daarbuiten: (testadres, "[TST voor <to>] ") of (None, reden).
    """
    if is_production():
        return to, ""
    if direct_active():  # mock-reservatie van de testpagina: het ingegeven adres zelf, met een kenteken
        return to, "[DEMO] "
    test = test_address(kind, hotel_id)
    if not test:
        what = "testadres e-mail" if kind == "email" else "testnummer sms en WhatsApp"
        return None, f"Niet verstuurd: geen {what} in de instellingen van het hotel (omgeving {environment()})."
    return test, f"[{environment().upper()} voor {to}] "
