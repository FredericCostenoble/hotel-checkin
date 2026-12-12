"""Wat de robot naar Lighthouse Reservation Manager mag kopiëren ([naar_lighthouse] in het hotelbestand).

Alles wat we wijzigen (pincode, status, labels, memo, ...) staat eerst in onze eigen opslag. Per soort kiest het
hotel of het (voorlopig) ook naar Lighthouse gaat, zodat elke soort apart getest kan worden. De hoofdschakelaar
"alles" zet alles in één keer aan of uit. In de monitor per omgeving te wijzigen (instellingen, tabblad Hotel).

Dit komt bovenop de andere voorwaarden: de hoofdschakelaar van de taak zelf ([schakelaars], bv. overschrijvingen)
en core/safety.py may_write_pms (PRD, of een testgast buiten PRD).
"""

from __future__ import annotations

from hotel_checkin.core import hotels

SECTION = "naar_lighthouse"
MASTER = "alles"
# Soort -> standaard als het hotelbestand ze niet noemt. Wat vandaag al naar Lighthouse gaat, staat standaard aan
# (zo verandert er niets in PRD); nieuwe soorten standaard uit.
KINDS = {
    "pincode": True,         # pincode bovenaan de opmerking (processes/pms_sync.py)
    "status": True,          # kamers op KLAAR OM IN TE CHECKEN (processes/pms_sync.py)
    "memo": True,            # regel in de interne memo + label NIET VERPLAATSEN (processes/stairs_memo.py)
    "ontbijt_label": True,   # label ONTBIJT (processes/breakfast_labels.py)
    "overschrijving": True,  # betaling Booking.com als overschrijving (processes/booking_payout.py)
    "betaalverzoek": True,   # online betaalverzoek (processes/pay_requests.py)
    "labels": False,         # labels gezet of weggehaald op ons planbord (processes/planboard_mirror.py)
    "kamer": False,          # reservatie op ons planbord naar een andere kamer verplaatst (zelfde periode)
    "datums": False,         # andere aankomst/vertrek, gewijzigd in het venster van het verblijf
}


def _on(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "ja", "aan")


def settings(hotel_id: str) -> dict:
    try:
        return hotels.load_hotel(hotel_id).get(SECTION, {}) or {}
    except KeyError:
        return {}


def allowed(hotel_id: str, kind: str) -> bool:
    """Mag deze soort naar Lighthouse? Hoofdschakelaar "alles" en de schakelaar van de soort."""
    if kind not in KINDS:
        raise ValueError(f"onbekende soort voor Lighthouse: {kind}")
    s = settings(hotel_id)
    return _on(s.get(MASTER), True) and _on(s.get(kind), KINDS[kind])


def overview(hotel_id: str) -> dict:
    """Voor de monitor: {"alles": bool, "<soort>": bool} zoals ze nu gelden (zonder de hoofdschakelaar)."""
    s = settings(hotel_id)
    return {MASTER: _on(s.get(MASTER), True), **{k: _on(s.get(k), d) for k, d in KINDS.items()}}


# ---------------------------------------------------------------- naar de Channel Manager

CM_SECTION = "naar_channel_manager"
# Soort -> standaard. Alles standaard uit: vandaag duwt Lighthouse RM zelf de beschikbaarheid naar de Channel Manager.
CM_KINDS = {
    "beschikbaarheid": False,  # beschikbaarheid opnieuw wegschrijven na een eigen wijziging (datums, nieuwe reservatie)
}


def cm_settings(hotel_id: str) -> dict:
    try:
        return hotels.load_hotel(hotel_id).get(CM_SECTION, {}) or {}
    except KeyError:
        return {}


def cm_allowed(hotel_id: str, kind: str) -> bool:
    """Mag deze soort naar de Channel Manager? Hoofdschakelaar "alles" (standaard uit) en de schakelaar van de soort."""
    if kind not in CM_KINDS:
        raise ValueError(f"onbekende soort voor de Channel Manager: {kind}")
    s = cm_settings(hotel_id)
    return _on(s.get(MASTER), False) and _on(s.get(kind), CM_KINDS[kind])
