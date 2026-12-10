"""Proces: de berichten uit de workflow van een hotel versturen (bevestiging, herinnering, ...).

Leest de workflow (core/workflow.py: per flow, standaard uit het hotelbestand, gewijzigd in de
monitor) en beslist per reservatie welke flow geldt en welke stap nu moet gebeuren. Elk bericht wordt één keer verstuurd (berichtenlog, tabel Messages).
Buiten PRD gaat alles naar het testadres (core/safety.py).

Veiligheid: alleen reservaties die na [messaging] start toegevoegd werden, en alleen als
[messaging] enabled_<omgeving> = true. Zo krijgen de reservaties die er al waren geen mail.

Late boeking (bv. 2 dagen voor aankomst): stappen met replaced_by = ["access_code"] vallen weg,
de gast krijgt meteen alleen de code-mail.

Kanalen (geen keuze voor de gast): per stap in de workflow (channels: email en/of whatsapp). Met whatsapp en een
gsm-nummer per WhatsApp; heeft het nummer geen WhatsApp, dan per sms. WhatsApp en sms pas als [messaging] phone = true
(Twilio betaald, WhatsApp-sjablonen goedgekeurd: [whatsapp] template_<stap>_<taal> = "HX..."). Stappen die meer vragen dan een bericht (access_code: eerst een code
bij Salto) of een kanaal dat er nog niet is (sms, WhatsApp), worden overgeslagen.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, date, datetime
from urllib.parse import quote, urlencode

from hotel_checkin.core import clock, workflow
from hotel_checkin.core.addresses import is_own_email
from hotel_checkin.core.config import hotel_setting
from hotel_checkin.core.models import Reservation, ReservationStatus, SendResult, normalize_language
from hotel_checkin.core.safety import environment
from hotel_checkin.guests import repository as guests
from hotel_checkin.messaging import email, sms, templates, whatsapp

TASK = "berichten"
READY_STEPS = ("confirmation", "reminder", "thank_you")  # stappen die alleen een bericht zijn


PLACEHOLDER_PIN = "XXXXXX"  # buiten PRD zolang Salto niet ingesteld is


def salto_ready(hotel_id: str) -> bool:
    from hotel_checkin.access import salto

    return salto.configured(hotel_id)


def test_mode(hotel_id: str) -> bool:
    """Buiten PRD (TST, codespace): ook de code-mail en het betaalverzoek versturen als Salto of
    Saferpay nog niet ingesteld zijn, met XXXXXX als code en een opmerking in de mail. In PRD
    blijven die stappen en de betaalknop weg tot alles ingesteld is."""
    return environment() != "prd"


def ready_steps(hotel_id: str) -> tuple[str, ...]:
    """access_code pas als Salto ingesteld is (eerst een pincode maken, dan versturen)."""
    if test_mode(hotel_id):
        return READY_STEPS + ("access_code",)
    return READY_STEPS + (("access_code",) if salto_ready(hotel_id) else ())


MODES = ("uit", "aan", "selectie")
SELECTED_KEY = "messages_selected"  # RobotState: reservaties met berichten aan (nodig als de schakelaar op selectie staat)
EXCLUDED_KEY = "messages_excluded"  # RobotState: reservaties met berichten uit (ook als de schakelaar aan staat)


def mode(hotel_id: str) -> str:
    """Hoofdschakelaar [schakelaars] berichten (per omgeving, standaard uit): uit, aan of selectie.
    selectie = alleen voor de reservaties die in de monitor aangevinkt zijn (om te testen, ook in PRD).
    Oude waarden true/false tellen als aan/uit."""
    flag = str(hotel_setting(hotel_id, "SCHAKELAARS_BERICHTEN", default="uit", shared=False)).strip().lower()
    if flag in ("selectie", "selection", "selected"):
        return "selectie"
    return "aan" if flag in ("true", "1", "ja", "aan", "on") else "uit"


def enabled(hotel_id: str) -> bool:
    """Gaat er (voor sommige reservaties) iets naar gasten? Mails, sms, WhatsApp en de pincodes bij Salto.
    Uit = er gaat niets naar gasten en er wordt geen code gemaakt. Per reservatie: for_reservation."""
    return mode(hotel_id) != "uit"


def _ids(hotel_id: str, key: str) -> set[str]:
    import json

    try:
        return set(json.loads(guests.get_state(hotel_id, key) or "[]"))
    except ValueError:
        return set()


def selected_ids(hotel_id: str) -> dict[str, set[str]]:
    """Keuze per reservatie (monitor): {"on": ids met berichten aan, "off": ids met berichten uit}."""
    return {"on": _ids(hotel_id, SELECTED_KEY), "off": _ids(hotel_id, EXCLUDED_KEY)}


def set_selected(hotel_id: str, reservation_id: str, on: bool) -> None:
    """Berichten voor één reservatie aan of uit zetten (monitor). Geldt bovenop de hoofdschakelaar:
    aan = deze reservatie krijgt ze ook als de schakelaar op selectie staat; uit = nooit, ook als hij aan staat."""
    import json

    picks = selected_ids(hotel_id)
    picks["on"] = picks["on"] | {reservation_id} if on else picks["on"] - {reservation_id}
    picks["off"] = picks["off"] - {reservation_id} if on else picks["off"] | {reservation_id}
    guests.set_state(hotel_id, SELECTED_KEY, json.dumps(sorted(picks["on"])))
    guests.set_state(hotel_id, EXCLUDED_KEY, json.dumps(sorted(picks["off"])))


def for_reservation(hotel_id: str, r: Reservation, picks: dict | None = None) -> bool:
    """Krijgt deze reservatie automatische berichten (en een pincode)? Schakelaar aan: ja, tenzij ze in de monitor
    uitgezet is; selectie: alleen als ze in de monitor aangezet is; uit: nee."""
    m = mode(hotel_id)
    if m == "uit":
        return False
    picks = picks if picks is not None else selected_ids(hotel_id)
    if r.reservation_id in picks["off"]:
        return False
    return m == "aan" or r.reservation_id in picks["on"]


def switch(hotel_id: str, name: str) -> bool:
    """Hoofdschakelaar van het hotel ([schakelaars] <naam>), standaard uit. Berichten: aan of selectie."""
    if name == "berichten":
        return enabled(hotel_id)
    flag = hotel_setting(hotel_id, f"SCHAKELAARS_{name.upper()}", default="false", shared=False)
    return str(flag).strip().lower() in ("true", "1", "ja", "aan")


# Hoofdschakelaars waarvoor de robot (Lighthouse) moet draaien. Staan ze allemaal uit, dan is de omgeving
# "bevroren": de robot start niet (meldingsmail, lijsten) en doet niets als het schema hem toch start.
ROBOT_SWITCHES = ("reservaties", "overschrijvingen", "berichten", "ontbijt_labels", "ontbijtlijst", "kuislijst")


def robot_needed(hotel_id: str) -> bool:
    return any(switch(hotel_id, name) for name in ROBOT_SWITCHES)


def before_start(r, begin: datetime | None) -> bool:
    """Valt deze reservatie buiten de berichten? Alleen als ze al bewaard was voor [messaging] start. Oudere
    boekingen die later binnengehaald worden (processes/backfill.py) volgen gewoon de regels van de workflow."""
    if not r.created_at:
        return True
    return begin is not None and r.created_at < begin


def start(hotel_id: str) -> datetime | None:
    value = hotel_setting(hotel_id, "MESSAGING_START", required=False, shared=False)
    if not value:
        return None
    s = datetime.fromisoformat(str(value))
    return s if s.tzinfo else s.replace(tzinfo=UTC)


CITY_TAX_UNIT_TEXT = {
    "nl": {"person_night": "{bedrag} per persoon per nacht", "person_stay": "{bedrag} per persoon per verblijf"},
    "fr": {"person_night": "{bedrag} par personne et par nuit", "person_stay": "{bedrag} par personne et par séjour"},
    "en": {"person_night": "{bedrag} per person per night", "person_stay": "{bedrag} per person per stay"},
    "de": {"person_night": "{bedrag} pro Person und Nacht", "person_stay": "{bedrag} pro Person und Aufenthalt"},
    "es": {"person_night": "{bedrag} por persona y noche", "person_stay": "{bedrag} por persona y estancia"},
}


def money(amount: float, currency: str = "EUR") -> str:
    symbol = {"EUR": "€"}.get(currency, currency)
    # vaste spatie: € en bedrag nooit op twee regels (smalle gsm)
    return f"{symbol}\u00a0{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pay_data(hotel_id: str, r: Reservation, cfg: dict, open_amount: float | None = None) -> dict:
    """Velden voor de betaalknop: openstaand bedrag (uit de folio in Lighthouse) met de prijzen
    erboven (_folio: lijnen, _total, _paid, _open), en de toeristenbelasting volgens de parameters."""
    p = cfg["parameters"]
    open_amount = r.open_amount if open_amount is None else open_amount
    cur = p["currency"]
    folio = []
    for x in r.folio:
        label = x["label"] + (f" ({x['qty']}×)" if x.get("qty") else "")
        folio.append((label, money(x["amount"], cur)))
    paid = (r.folio_total - open_amount) if r.folio_total is not None and open_amount is not None else None
    lang = r.guest.language if r.guest.language in CITY_TAX_UNIT_TEXT else "en"
    return {
        "toeristenbelasting": money(workflow.city_tax(hotel_id, r, cfg), p["currency"]),
        "toeristenbelasting_tarief": CITY_TAX_UNIT_TEXT[lang][p["city_tax_unit"]].format(
            bedrag=money(p["city_tax_amount"], p["currency"])),
        "openstaand_bedrag": money(open_amount, p["currency"]) if open_amount is not None else "",
        "kanaal": r.source or "",
        "_folio": folio,
        "_total": money(r.folio_total, cur) if r.folio_total is not None else "",
        "_paid": money(paid, cur) if paid and paid > 0.004 else "",
        "_open": money(open_amount, cur) if open_amount is not None else "",
    }


def mail_content(step: workflow.Step, r: Reservation) -> dict[str, bool]:
    """Inhoud van de mail voor deze gast. Formulier al ingevuld: in plaats van de vraag om het in te
    vullen een korte bevestiging met een knop om de gegevens aan te passen."""
    content = step.mail_content()
    if r.checkin_completed_at and content.get("checkin_form"):
        content["checkin_form"] = False
        content["checkin_form_done"] = True
    return content


def payments_ready(hotel_id: str) -> bool:
    """Betaalknop via de betaallink van Lighthouse (Saferpay achter Lighthouse). De knop en het
    betaalverzoek komen per reservatie pas als er een link is (has_pay_link)."""
    return True


def waiting_for_pay_link(hotel_id: str, step: workflow.Step, r: Reservation, cfg: dict, today: date) -> bool:
    """Moet deze mail met betaalknop nog even wachten op de betaallink? Ja als er iets openstaat, er nog geen
    link is, en de robot het betaalverzoek gaat maken of net maakte (processes/pay_requests.py). Na 2 uur
    zonder link gaat de mail toch (zonder werkende knop), zodat de gast niet zonder code-mail blijft."""
    if step.pay == "none" or r.invoice_later or has_pay_link(r) or (r.open_amount is not None and r.open_amount <= 0.004):
        return False
    from hotel_checkin.processes import pay_requests

    if r.pay_requested_at:
        return datetime.now(UTC) - r.pay_requested_at < pay_requests.WAIT_FOR_MAIL
    return pay_requests.candidate(r, today, cfg, unknown_open=True) is not None


def has_pay_link(r: Reservation) -> bool:
    """Betaallink van Lighthouse bij deze reservatie (uit het betaalverzoek in checkin@)."""
    return bool(r.pay_link)


def room_info(hotel_id: str, room: str, language: str) -> dict:
    """Hoe een kamer heet in de berichten, volgens [kamers] in het hotelbestand (of de monitor):
    floor: verdieping (standaard het eerste cijfer van het kamernummer: 12 = 1, 23 = 2; leeg = geen);
    name, short, access: eigen naam, korte uitleg voor de sms en uitleg over de ingang ([kamers.<nummer>],
    per taal naam_nl, kort_nl, toegang_nl, ...; leeg als de kamer gewoon via de voordeur bereikbaar is)."""
    from hotel_checkin.core.hotels import load_hotel

    cfg = load_hotel(hotel_id).get("kamers", {})
    own = cfg.get(str(room)) if isinstance(cfg.get(str(room)), dict) else {}
    lang = language if language in templates.LANGUAGES else "en"

    def text(key: str) -> str:
        return str(own.get(f"{key}_{lang}") or own.get(f"{key}_en") or own.get(f"{key}_nl") or "").strip()

    if "verdieping" in own:
        floor = str(own["verdieping"]).strip()
    elif cfg.get("verdieping_regel", "eerste_cijfer") == "eerste_cijfer" and str(room).isdigit() and len(str(room)) >= 2:
        floor = str(room)[:-1]  # 12 -> 1, 23 -> 2, 105 -> 10
    else:
        floor = ""
    return {"floor": floor, "name": text("naam"), "short": text("kort"), "access": text("toegang")}


def room_codes(hotel_id: str, r: Reservation) -> list[dict]:
    """Pincodes per kamer voor de berichten: kamer, pincode, tekst voor de mail ("Kamer 16, 1e verdieping",
    "Kamer 2, historische suite"), korte vorm voor sms en WhatsApp ("16 verdiep 1", "2 (eigen ingang ...)")
    en de uitleg over een eigen ingang. Buiten PRD zonder Salto: XXXXXX per kamer."""
    lang = normalize_language(r.guest.language)
    texts = templates.load_texts(hotel_id, lang)["algemeen"]
    if r.access_codes:
        codes = [(c["room"], c["pin"]) for c in r.access_codes]
    elif test_mode(hotel_id) and not salto_ready(hotel_id):
        codes = [(room, PLACEHOLDER_PIN) for room in (r.rooms or ["?"])]
    else:
        return []
    out = []
    for room, pin in codes:
        info = room_info(hotel_id, room, lang)
        what = info["name"] or (texts["verdieping"].format(n=info["floor"]) if info["floor"] else "")
        label = texts["kamer_code"].format(kamer=room, wat=what) if what else texts["kamer_code"].split(",")[0].format(kamer=room)
        short = (f"{room} ({info['short']})" if info["short"]
                 else f"{room} {texts['verdieping_kort'].format(n=info['floor'])}" if info["floor"] else str(room))
        out.append({"room": room, "pin": pin, "label": label, "short": short, "access": info["access"]})
    return out


def _checkout(hotel_id: str, r: Reservation):
    from hotel_checkin.processes import grant_access

    return grant_access.checkout_at(hotel_id, r)


def message_data(hotel_id: str, r: Reservation) -> dict[str, str]:
    lang = r.guest.language
    code = {}
    codes = room_codes(hotel_id, r)
    if codes:
        code = {"_codes": [(c["label"], c["pin"]) for c in codes],
                "_access": [(c["label"], c["access"]) for c in codes if c["access"]]}
    if r.access_pin:
        code |= {"pincode": r.access_pin,
                "code_geldig_van": templates.format_moment(r.access_valid_from, lang) if r.access_valid_from else "",
                # in de mail: de officiële check-out, niet de marge van de kamerdeur bij Salto
                "code_geldig_tot": templates.format_moment(_checkout(hotel_id, r), lang) if r.access_valid_until else ""}
    return {**code,
        "voornaam": r.guest.first_name or r.guest.last_name, "achternaam": r.guest.last_name,
        "reservatienummer": r.booking_number or "", "kamertype": r.room_type or "",
        "kamernummer": ", ".join(r.rooms), "aankomst": templates.format_date(r.arrival, lang),
        "vertrek": templates.format_date(r.departure, lang), "token": r.token or "",
        "_rooms": list(r.rooms),  # meer dan één kamer: "6 kamers: 31, 14, ..." in plaats van het kamertype
    }


MAX_ATTEMPTS = 3  # per stap en kanaal; daarna niet meer opnieuw (staat rood in de monitor)
# WhatsApp-sjabloon: welke gegevens in welke plaats ({{1}}, {{2}}, ...), per berichttype
# checkin_suffix: het deel van de formulierlink na het vaste begin, voor de knop van het sjabloon
# (zie docs/whatsapp-sjablonen.md voor de teksten).
# Plaatsen van de sjablonen uit [whatsapp] in de instellingen (oude manier, zonder pincode). Sjablonen uit de monitor
# bewaren zelf welke plaatsen ze hebben (whatsapp_templates.active).
WHATSAPP_VARIABLES = {
    "confirmation": ("voornaam", "checkin_suffix"),
    "reminder": ("voornaam", "checkin_suffix"),
    "access_code": ("kamer_kort", "checkin_suffix"),  # per kamer, knop naar het formulier (code, betalen)
    "room_change": ("kamer_kort", "checkin_suffix"),  # knop naar de app (pincode staat daar)
    "incoming_forward": ("kanaal", "afzender", "bericht", "wa_guest"),  # processes/incoming.py, naar het hotel
    "reply_info": ("voornaam", "reservatie", "wa_text"),
    "incoming_reply": ("wa_text",),  # processes/incoming.py, automatisch antwoord met knop  # apart bericht na het eerste bericht per nummer (send_reply_info), knop naar wa.me
}
REPLY_INFO = "reply_info"
REPLY_INFO_ATTEMPTS = 2


def phone_enabled(hotel_id: str) -> bool:
    """WhatsApp en sms aan? (zodra Twilio betaald is en de sjablonen goedgekeurd zijn). Op de testpagina
    (mock-reservaties, nooit in PRD) altijd: daar moet de hele flow te zien zijn."""
    from hotel_checkin.core.safety import direct_active

    if direct_active():
        return True
    return str(hotel_setting(hotel_id, "MESSAGING_PHONE", default="false", shared=False)).lower() == "true"


def whatsapp_choice(hotel_id: str, step: str, language: str) -> tuple[str | None, tuple[str, ...]]:
    """Goedgekeurd WhatsApp-sjabloon (Twilio ContentSid, HX...) voor dit bericht en deze taal, met de waarden per
    plaats: eerst de versie die in de monitor ingediend en goedgekeurd werd (processes/whatsapp_templates.py), anders
    [whatsapp] in de instellingen. Ontbreekt de taal, dan Engels."""
    from hotel_checkin.processes import whatsapp_templates

    for lg in (language, "en"):
        a = whatsapp_templates.active(hotel_id, step, (lg or "").lower())
        if a:
            return a
    sid = hotel_setting(hotel_id, f"WHATSAPP_TEMPLATE_{step.upper()}_{language.upper()}", required=False, shared=False) \
        or hotel_setting(hotel_id, f"WHATSAPP_TEMPLATE_{step.upper()}_EN", required=False, shared=False)
    return sid, WHATSAPP_VARIABLES.get(step, ())


def whatsapp_template(hotel_id: str, step: str, language: str) -> str | None:
    """Alleen de SID van whatsapp_choice."""
    return whatsapp_choice(hotel_id, step, language)[0]


def status_url(hotel_id: str, reservation_id: str, message_id: str) -> str | None:
    """Adres waar Twilio meldt of het bericht aankwam (alleen in Azure)."""
    host = os.environ.get("WEBSITE_HOSTNAME")
    if not host:
        return None
    return f"https://{host}/api/twilio/status?" + urlencode({"h": hotel_id, "r": reservation_id, "m": message_id})


def _rendered(hotel_id: str, step: workflow.Step, r: Reservation, cfg: dict, extra: dict | None = None):
    test = test_mode(hotel_id)
    # Betaalknop alleen als er nog iets openstaat (volledig betaald, bv. niet annuleerbaar via de website: geen knop)
    open_now = r.paid is not True and (r.open_amount is None or r.open_amount > 0.004) and not r.invoice_later
    pay = step.pay if open_now and (has_pay_link(r) or test) else "none"
    if pay == "open_amount" and workflow.room_paid(r) and r.open_amount is not None:
        pay = "tax_only"  # alleen de toeristenbelasting: online op voorhand of ter plaatse (geen voorwaarde voor de code)
    if r.invoice_later and step.pay != "none":
        pay = "invoice"  # factuur achteraf: geen betaalknop, wel zeggen dat de factuur volgt
    data = {**message_data(hotel_id, r), **pay_data(hotel_id, r, cfg), **(extra or {})}
    if r.pay_link:
        data["betaal_link"] = r.pay_link
    notes = []
    if test and step.mail_content().get("code") and not salto_ready(hotel_id):
        data.setdefault("pincode", PLACEHOLDER_PIN)
        data.setdefault("_codes", [(c["label"], c["pin"]) for c in room_codes(hotel_id, r)])
        data.setdefault("_access", [(c["label"], c["access"]) for c in room_codes(hotel_id, r) if c["access"]])
        if not r.access_valid_from:
            from hotel_checkin.processes import grant_access

            start, _end = grant_access.period(hotel_id, r)
            data["code_geldig_van"] = templates.format_moment(start, r.guest.language)
            data["code_geldig_tot"] = templates.format_moment(grant_access.checkout_at(hotel_id, r), r.guest.language)
        notes.append("Salto is nog niet actief: de pincode is een voorbeeld en werkt niet.")
    if test and pay != "none" and not has_pay_link(r):
        data["betaal_link"] = "#nog-geen-betaallink"
        if not data.get("openstaand_bedrag"):
            data["openstaand_bedrag"] = "€\u00a0XXX"
        notes.append("Nog geen betaallink van Lighthouse voor deze reservatie: de betaalknop werkt nog niet.")
    if notes:
        data["_test_note"] = "TEST: " + " ".join(notes)
    return templates.render(hotel_id, step.step, r.guest.language, data, mail_content(step, r), pay), data


def send_mail(hotel_id: str, step: workflow.Step, r: Reservation, cfg: dict, to: str | None = None,
              extra: dict | None = None) -> SendResult:
    msg, _ = _rendered(hotel_id, step, r, cfg, extra)
    reply_to = templates.load_hotel_config(hotel_id).get("hotel", {}).get("email")
    sender = hotel_setting(hotel_id, "VERZENDING_MAIL_AFZENDER", shared=False)
    return email.send_email(to=to or r.guest.email, subject=msg.subject, html_body=msg.html, sender=sender, hotel_id=hotel_id,
                            reply_to=reply_to)


_LOOKUP = object()


def profile_email(r: Reservation) -> str | None:
    """Eigen e-mailadres uit het gastprofiel (bv. van een vorig verblijf of check-in-formulier)."""
    from hotel_checkin.guests import profiles

    g = profiles.get_profile(r.hotel_id, r.guest_id) if r.guest_id else None
    return g.email if g and g.email_own and is_own_email(g.email) else None


_PREFS: dict[tuple[str, str], tuple[float, dict, set]] = {}


def contact_prefs(r: Reservation) -> tuple[dict, set, list[str], list[str]]:
    """Wat het hotel in het gastprofiel aanvinkte: (vinkjes per adres, uitgezette kanalen, eigen e-mailadressen en
    gsm-nummers van het profiel). Kort onthouden: de monitor vraagt dit voor elke reservatie."""
    import time

    from hotel_checkin.guests import profiles

    if not r.guest_id:
        return {}, set(), [], []
    key, now = (r.hotel_id, r.guest_id), time.monotonic()
    hit = _PREFS.get(key)
    if hit is None or now - hit[0] > 30:
        g = profiles.get_profile(r.hotel_id, r.guest_id)
        hit = (now, {"prefs": dict(g.contact_prefs), "muted": set(g.muted_channels),
                     "emails": [e for e in (g.email, g.backup_email, *g.known_emails) if e],
                     "phones": [p for p in (g.phone, g.backup_phone, *g.known_phones) if p]} if g else {}, set())
        _PREFS[key] = hit
    d = hit[1]
    return d.get("prefs", {}), d.get("muted", set()), d.get("emails", []), d.get("phones", [])


def pref_key(channel: str, to: str) -> str:
    return f"{channel}:{(to or '').strip().lower()}"


def use_channel(prefs: dict, muted: set, channel: str, to: str) -> bool:
    """Mag dit kanaal naar dit adres? Het vinkje van het hotel gaat voor; anders niet als het kanaal uit staat."""
    p = prefs.get(pref_key(channel, to))
    return p if p is not None else channel not in muted


def recipients(r: Reservation, kind: str, own_from_profile=_LOOKUP) -> list[str]:
    """Adressen van de gast. kind: "email" of "phone". Dubbels vallen weg.

    E-mail: de eigen adressen van de reservatie (hoofdadres en extra adres, het check-in-formulier
    gaat voor). Is er geen eigen adres, dan het eigen adres uit het gastprofiel (terugkerende gast).
    Pas als er nergens een eigen adres is: het doorstuuradres van Booking.com, Expedia, ... Dat is per
    reservatie verschillend en wordt dus nooit bij een andere reservatie gebruikt.

    Daarna de vinkjes Verblijf uit het gastprofiel (het hotel kan ze omwisselen): een adres dat uitgevinkt is, valt
    weg; een adres van de gast dat aangevinkt is, komt erbij (bv. het doorstuuradres in plaats van het eigen adres).
    Nooit een nepnummer van een boekingssite.
    """
    if kind == "phone":
        from hotel_checkin.checkin.service import placeholder_phone

        # Alleen nummers die de gast zelf in het check-in-formulier invulde (toestemming voor WhatsApp en sms),
        # nooit een nummer dat alleen van de boekingssite komt; geen nepnummer
        consent = set(r.guest.phone_consent or [])
        values = [p for p in (r.guest.phone, r.guest.backup_phone) if p in consent and not placeholder_phone(p)]
    else:
        values = [v for v in (r.guest.email, r.guest.backup_email) if is_own_email(v)]
        if not values:
            own = profile_email(r) if own_from_profile is _LOOKUP else own_from_profile
            values = [own] if own else [v for v in (r.guest.email, r.guest.relay_email) if v]
    from hotel_checkin.checkin.service import placeholder_phone

    prefs, _muted, p_emails, p_phones = contact_prefs(r)
    if prefs:
        if kind == "phone":
            pool = [p for p in (r.guest.phone, r.guest.backup_phone, *p_phones) if p and not placeholder_phone(p)]
            on = lambda p: any(prefs.get(pref_key(c, p)) for c in ("whatsapp", "sms"))
            off = lambda p: all(prefs.get(pref_key(c, p)) is False for c in ("whatsapp", "sms"))
        else:
            pool = [e for e in (r.guest.email, r.guest.backup_email, r.guest.relay_email, *p_emails) if e]
            on = lambda e: prefs.get(pref_key("email", e)) is True
            off = lambda e: prefs.get(pref_key("email", e)) is False
        values = [v for v in values if v and not off(v)] + [v for v in pool if on(v)]
    out: list[str] = []
    for v in values:
        if v and v.strip().lower() not in [o.lower() for o in out]:
            out.append(v.strip())
    return out


def _same(a: str, b: str) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


def deliver(hotel_id: str, step: workflow.Step, r: Reservation, cfg: dict,
            only: tuple[str, str] | None = None, note: str = "", key: str = "",
            extra: dict | None = None) -> list[tuple[str, SendResult]]:
    """Stuur één stap naar de gast via alle kanalen en adressen die nu aan de beurt zijn.

    Per adres (hoofdadres en extra adres uit het formulier): altijd per mail (tenzij het hotel
    een kanaal voor deze gast uitzette). Per gsm-nummer ook per WhatsApp; heeft het nummer geen
    WhatsApp (mislukt meteen, of Twilio meldt het later), dan per sms. Elke poging staat in het
    berichtenlog met de ontvanger; na MAX_ATTEMPTS mislukte pogingen per kanaal en adres stopt het.

    only=(kanaal, adres): opnieuw versturen vanuit de monitor, alleen dat kanaal en adres, ook als
    het al eens lukte. note komt in het berichtenlog.

    key: voor een bericht dat meer dan eens kan (kamerwissel): elke wissel apart gevolgd (veld room).
    extra: bijkomende velden voor de tekst (bv. oude en nieuwe kamer).

    Code-mail: per gsm-nummer één sms of WhatsApp per kamer ("Uw verblijf @ Hotel Lucca, kamer 16 verdiep 2,
    code: 2242 ↵"), elk apart gevolgd in het berichtenlog (veld room).
    """
    rows = [m for m in guests.messages_for(hotel_id, r.reservation_id) if m["message_type"] == step.step]
    prefs, muted, _e, _p = contact_prefs(r)

    def mine(m: dict, channel: str, to: str, room: str) -> bool:
        return m["channel"] == channel and _same(m.get("recipient", ""), to) and (m.get("room") or "") == room

    def done(channel: str, to: str, room: str = "") -> bool:
        return any(m["ok"] and mine(m, channel, to, room) for m in rows)

    def tries(channel: str, to: str, room: str = "") -> int:
        return sum(1 for m in rows if mine(m, channel, to, room))

    def wanted(channel: str, to: str, room: str = "") -> bool:
        if only:
            return only[0] == channel and _same(only[1], to)
        return use_channel(prefs, muted, channel, to) and not done(channel, to, room) and tries(channel, to, room) < MAX_ATTEMPTS

    out: list[tuple[str, SendResult]] = []
    # Met de hand (monitor): precies dat kanaal en adres, ook een adres dat niet bij de reservatie hoort
    # Automatisch: alleen de kanalen van de stap in de workflow (mail, WhatsApp met sms als terugval)
    email_targets = [only[1]] if only and only[0] == "email" else (
        [] if only or "email" not in step.channels else recipients(r, "email"))
    for to in email_targets:
        if wanted("email", to, key):
            result = send_mail(hotel_id, step, r, cfg, to=to, extra=extra)
            guests.log_message(hotel_id, r.reservation_id, step.step, result, note=note, room=key)
            out.append(("email", result))
    phones = [only[1]] if only and only[0] != "email" else (
        [] if only or "whatsapp" not in step.channels else recipients(r, "phone"))
    if not phones or not phone_enabled(hotel_id):
        return out
    msg, data = _rendered(hotel_id, step, r, cfg, extra)
    template, names = whatsapp_choice(hotel_id, step.step, r.guest.language)
    lang = normalize_language(r.guest.language)
    values = {**data, "checkin_link": templates.checkin_link(hotel_id, r.token or "", lang),
              "checkin_suffix": templates.checkin_suffix(hotel_id, r.token or "", lang)}
    phone_ok: list[tuple[str, str]] = []  # (kanaal, nummer) waar nu een bericht vertrok: daarna reply_info
    for room, text, vals in phone_messages(hotel_id, step, r, msg.sms, values):
        variables = {str(i): str(vals.get(k, "")) for i, k in enumerate(names, 1)}
        for to in phones:
            if not only and (done("whatsapp", to, room) or done("sms", to, room)):
                continue
            wa_ok = False
            if template and ((only and wanted("whatsapp", to)) or
                             (not only and use_channel(prefs, muted, "whatsapp", to) and tries("whatsapp", to, room) == 0)):
                mid = guests.new_message_id()
                result = whatsapp.send_whatsapp_template(hotel_id, to, template, variables,
                                                         status_callback=status_url(hotel_id, r.reservation_id, mid))
                guests.log_message(hotel_id, r.reservation_id, step.step, result, message_id=mid, note=note, room=room)
                out.append(("whatsapp", result))
                wa_ok = result.ok
                if wa_ok:
                    phone_ok.append(("whatsapp", to))
            if wa_ok or not text or not wanted("sms", to, room):
                continue  # sms alleen als WhatsApp mislukt (meteen of later gemeld door Twilio)
            mid = guests.new_message_id()
            result = sms.send_sms(hotel_id, to, text, status_callback=status_url(hotel_id, r.reservation_id, mid))
            fallback = "terugval: geen WhatsApp" if template and not only else ""
            guests.log_message(hotel_id, r.reservation_id, step.step, result, message_id=mid,
                               note=", ".join(x for x in (note, fallback) if x), room=room)
            out.append(("sms", result))
            if result.ok:
                phone_ok.append(("sms", to))
    for channel, to in ([] if only else dict.fromkeys(phone_ok)):
        if (sent := send_reply_info(hotel_id, r, to, channel)) is not None:
            out.append(sent)
    return out


def send_reply_info(hotel_id: str, r: Reservation, to: str, channel: str) -> tuple[str, SendResult] | None:
    """Eén keer per reservatie en gsm-nummer, als apart bericht meteen na het eerste automatische bericht: dit is een
    automatisch bericht, antwoorden gaan naar het team, dat persoonlijk antwoordt vanaf het WhatsApp-nummer van het
    hotel ([twilio] contact_whatsapp). Via hetzelfde kanaal als dat eerste bericht: WhatsApp-sjabloon reply_info
    (door Meta goed te keuren; zonder goedgekeurd sjabloon nog niets, dan bij het volgende bericht), of sms
    (texts/<taal>.toml, [incoming] info_sms). Zonder WhatsApp-nummer van het hotel: niets."""
    from hotel_checkin.core.hotels import load_hotel
    from hotel_checkin.processes import incoming

    if not load_hotel(hotel_id).get("twilio", {}).get("contact_whatsapp"):
        return None
    rows = [m for m in guests.messages_for(hotel_id, r.reservation_id)
            if m["message_type"] == REPLY_INFO and _same(m.get("recipient", ""), to)]
    if any(m["ok"] for m in rows) or len(rows) >= REPLY_INFO_ATTEMPTS:
        return None
    lang = normalize_language(r.guest.language)
    mid = guests.new_message_id()
    if channel == "whatsapp":
        template, names = whatsapp_choice(hotel_id, REPLY_INFO, lang)
        if not template:
            return None
        # De knop: https://wa.me/<hotel>?text= + begintekst met naam en reservatie (url-gecodeerd)
        values = {"voornaam": r.guest.first_name or "", "reservatie": r.booking_number or r.reservation_id,
                  "wa_text": quote(incoming.guest_start(hotel_id, lang, r))}
        variables = {str(i): values.get(k, "") for i, k in enumerate(names, 1)}
        result = whatsapp.send_whatsapp_template(hotel_id, to, template, variables,
                                                 status_callback=status_url(hotel_id, r.reservation_id, mid))
    else:
        text = incoming.info_sms(hotel_id, lang, r)
        if not text:
            return None
        result = sms.send_sms(hotel_id, to, text, status_callback=status_url(hotel_id, r.reservation_id, mid))
    guests.log_message(hotel_id, r.reservation_id, REPLY_INFO, result, message_id=mid,
                       note="automatisch bericht: antwoorden via het WhatsApp-nummer van het hotel")
    return channel, result


def phone_messages(hotel_id: str, step: workflow.Step, r: Reservation, sms_text: str,
                   values: dict) -> list[tuple[str, str, dict]]:
    """Sms en WhatsApp voor een stap: (kamer, tekst, waarden voor het WhatsApp-sjabloon). De code-mail
    geeft één bericht per kamer met haar eigen code; andere stappen één bericht (kamer leeg)."""
    codes = room_codes(hotel_id, r) if step.step == "access_code" else []
    if not codes:
        return [(values.get("_key", ""), sms_text, values)]
    texts = templates.load_texts(hotel_id, normalize_language(r.guest.language))["access_code"]
    out = []
    for c in codes:
        fields = {**values, "kamer": c["room"], "kamer_kort": c["short"], "pincode": c["pin"]}
        # met de velden van het hotel ({hotel_naam}), zoals in de andere teksten
        hotel_fields = templates._config_fields(templates.load_hotel_config(hotel_id))
        text = templates._fill(texts["sms_kamer"], templates._Fields({**hotel_fields, **fields}))
        out.append((c["room"], text, fields))
    return out


def resend(hotel_id: str, reservation_id: str, step_name: str, channel: str, to: str, user: str) -> dict:
    """Eén bericht nu (opnieuw) versturen vanuit de monitor, naar één kanaal en adres.
    Buiten PRD gaat het zoals altijd naar het testadres (core/safety.py)."""
    if not enabled(hotel_id):
        return {"ok": False, "error": "Berichten staan uit in deze omgeving"}
    r = guests.get_reservation(hotel_id, reservation_id)
    if r is None:
        return {"ok": False, "error": "Reservatie niet gevonden"}
    # Elk geldig adres mag (ook een ander dan dat van de reservatie); het wordt niet bewaard.
    from hotel_checkin.checkin.service import EMAIL_RE, normalize_phone

    if channel == "email":
        to = (to or "").strip().lower()
        if not EMAIL_RE.match(to):
            return {"ok": False, "error": "Ongeldig e-mailadres"}
    else:
        to = normalize_phone(to or "") or ""
        if not to:
            return {"ok": False, "error": "Ongeldig gsm-nummer (met landcode, bv. +32...)"}
    if channel != "email" and not phone_enabled(hotel_id):
        return {"ok": False, "error": "WhatsApp en sms zijn nog niet actief"}
    cfg = workflow.config(hotel_id)
    step = next((s for s in workflow.steps_for(hotel_id, r, cfg) if s.step == step_name), None)
    if step is None or step.step not in ready_steps(hotel_id):
        return {"ok": False, "error": "Dit bericht kan nog niet verstuurd worden"}
    if step.step == "access_code" and not r.access_pin and not workflow.room_paid(r):
        return {"ok": False, "error": "De kamer is nog niet betaald: geen pincode (toeristenbelasting mag openstaan)"}
    if step.step == "access_code" and not code_ready(hotel_id, r, []):
        return {"ok": False, "error": "Nog geen pincode bij Salto"}
    results = deliver(hotel_id, step, r, cfg, only=(channel, to), note=f"opnieuw verstuurd door {user or 'monitor'}")
    if not results:
        reason = "geen goedgekeurd WhatsApp-sjabloon voor dit bericht" if channel == "whatsapp" else "geen sms-tekst voor dit bericht"
        return {"ok": False, "error": f"Niets verstuurd: {reason}"}
    return {"ok": all(res.ok for _, res in results),
            "error": "; ".join(res.error or "" for _, res in results if not res.ok)}


def muted_channels(hotel_id: str, r: Reservation) -> set[str]:
    """Kanalen die het hotel voor deze gast uitzette (tabblad Gasten), om boze klanten te vermijden."""
    from hotel_checkin.guests import profiles

    if not r.guest_id:
        return set()
    g = profiles.get_profile(hotel_id, r.guest_id)
    return set(g.muted_channels) if g else set()


def plan(hotel_id: str, r: Reservation, rows: list[dict], cfg: dict, ready: tuple[str, ...],
         today: date, begin: datetime | None, on: bool, phone: bool = False,
         muted: set[str] | frozenset = frozenset(), own_email=_LOOKUP, selected: dict | None = None) -> list[dict]:
    """De tijdlijn van één reservatie voor de monitor: per stap van haar flow wat er gebeurde of
    nog gaat gebeuren. state: sent, failed, planned, due, skipped, off. reason bij skipped/off.
    channels: per kanaal wat er gebeurt (mail altijd; WhatsApp met gsm-nummer, sms als terugval).
    Het scherm toont per kanaal de pogingen uit het berichtenlog."""
    channels = []
    for to in recipients(r, "email", own_email):
        channels.append({"channel": "email", "to": to, "reason": "muted" if "email" in muted else ""})
    off = "" if phone else "phone_off"
    for to in recipients(r, "phone"):
        channels.append({"channel": "whatsapp", "to": to, "reason": "muted" if "whatsapp" in muted else off})
        channels.append({"channel": "sms", "to": to, "reason": "muted" if "sms" in muted else off or "fallback"})
    steps = workflow.steps_for(hotel_id, r, cfg)  # kanaal en tarief
    switched_on = {s.step for s in workflow._steps_from(cfg, workflow.flow_for(hotel_id, r, cfg)) if s.enabled}
    active = [s for s in steps if s.enabled and s.step in ready]  # alleen wat echt verstuurd kan worden vervangt iets
    out = []
    for step in steps:
        mine = [m for m in rows if m["message_type"] == step.step]
        due = step.due_date(r) or (r.created_at.date() if r.created_at else None)
        # Kanaal niet aangevinkt bij deze stap (workflow): zo tonen, met de reden
        mine_ch = [c | {"reason": c["reason"] or "step_off"} if ("whatsapp" if c["channel"] == "sms" else c["channel"])
                   not in step.channels else c for c in channels]
        item = {"step": step.step, "when": step.when, "days": step.days,
                "due": due.isoformat() if due else "", "state": "", "reason": "", "channels": mine_ch}
        failed_now = [c for c in step.only_if if not workflow.CONDITIONS[c](r)]
        if any(m["ok"] for m in mine):
            item["state"] = "sent"
        elif mine:
            item["state"] = "failed"
        elif not step.enabled and step.step in switched_on:
            item.update(state="off", reason="rate_off_" + workflow.rate_of(r))  # niets aangevinkt voor dit tarief
        elif not step.enabled:
            item.update(state="off", reason="disabled")
        elif not on:
            item.update(state="off", reason="messaging_off")
        elif not for_reservation(hotel_id, r, selected):
            item.update(state="off", reason="not_selected")  # in de monitor uitgezet, of schakelaar op selectie en niet aangezet
        elif before_start(r, begin):
            item.update(state="off", reason="before_start")
        elif failed_now:
            item.update(state="skipped", reason="condition:" + ",".join(failed_now))
        elif step.when == "after_booking" and workflow.stored_late(r):
            item.update(state="skipped", reason="stored_late")
        elif workflow._booked_late(step, r):
            item.update(state="skipped", reason="booked_late")
        elif workflow.is_due(step, r, today):
            if workflow.is_replaced(step, r, today, active):
                item.update(state="skipped", reason="later_due")
            elif step.step not in ready:
                item.update(state="planned", reason="not_ready", due=today.isoformat())  # zodra dit gebouwd is
            elif not (recipients(r, "email", own_email) or recipients(r, "phone")):
                item.update(state="skipped", reason="no_contact")
            else:
                item["state"] = "due"
        elif due and due > today:
            item.update(state="planned", reason="" if step.step in ready else "not_ready")
        else:
            item.update(state="skipped", reason="window_passed")
        out.append(item)
    return out


def run(hotel_id: str, today: date | None = None) -> int:
    """Verstuur wat nu moet. Geeft het aantal verstuurde berichten terug."""
    if not enabled(hotel_id):
        return 0
    begin = start(hotel_id)
    if begin is None:
        logging.warning("%s: [messaging] start ontbreekt, niets verstuurd", hotel_id)
        return 0
    today = today or clock.today(hotel_id)
    started = datetime.now(UTC)
    cfg = workflow.config(hotel_id)
    ready = ready_steps(hotel_id)
    sent, failed = [], []
    chosen = selected_ids(hotel_id)
    for r in guests.list_reservations(hotel_id):
        if before_start(r, begin) or not (r.guest.email or r.guest.phone) or not for_reservation(hotel_id, r, chosen):
            continue
        all_steps = [s for s in workflow.steps_for(hotel_id, r, cfg) if s.enabled]  # kanaal en tarief
        # Alleen stappen die nu echt verstuurd kunnen worden, vervangen een eerdere stap
        sendable = [s for s in all_steps if s.step in ready]
        for step in sendable:
            if not workflow.is_due(step, r, today) or not step.conditions_met(r):
                continue
            if workflow.is_replaced(step, r, today, sendable):
                continue
            if step.step == "access_code" and not code_ready(hotel_id, r, failed):
                continue
            if waiting_for_pay_link(hotel_id, step, r, cfg, today):
                continue  # de robot maakt het betaalverzoek; de mail wacht op de link (hoogstens 2 uur)
            # Vervangt deze stap eerdere (late boeking)? Dan ook hun inhoud, als die nog niet verstuurd zijn
            earlier = workflow.replaced_steps(step, r, today, sendable)
            if earlier:
                done = {m["message_type"] for m in guests.messages_for(hotel_id, r.reservation_id) if m["ok"]}
                step = workflow.with_content_of(step, [s for s in earlier if s.step not in done])
            for channel, result in deliver(hotel_id, step, r, cfg):
                label = f"{step.step} {channel} {r.booking_number or r.reservation_id[:8]}"
                (sent if result.ok else failed).append(label + ("" if result.ok else f" ({result.error})"))
    for r in guests.list_reservations(hotel_id):  # kamerwissel na de code-mail: nieuwe kamer, zelfde code
        if not for_reservation(hotel_id, r, chosen):
            continue
        for channel, result, label in notify_room_change(hotel_id, r, cfg, today):
            (sent if result.ok else failed).append(label + ("" if result.ok else f" ({result.error})"))
    if sent or failed:
        note = ", ".join(sent) + (f". Mislukt: {'; '.join(failed)}" if failed else "")
        guests.log_robot_run(hotel_id, TASK, started, not failed, len(sent) + len(failed), len(sent), note[:1900])
    return len(sent)


ROOM_CHANGE = "room_change"


def room_change_data(hotel_id: str, r: Reservation, move: dict) -> dict:
    """Velden voor het bericht over een kamerwissel: oude en nieuwe kamer (met verdieping of naam), de code
    van de nieuwe kamer en, als die kamer een eigen ingang heeft, de uitleg."""
    lang = normalize_language(r.guest.language)
    texts = templates.load_texts(hotel_id, lang)["algemeen"]
    code = next((c for c in room_codes(hotel_id, r) if c["room"] == move["to"]), None)
    if code is None:
        return {}
    return {"oude_kamer": move["from"], "nieuwe_kamer": code["label"][0].lower() + code["label"][1:],
            "kamer_kort": code["short"], "pincode": code["pin"], "toegang": code["access"],
            "eigen_ingang_titel": texts["eigen_ingang"] if code["access"] else "",
            "_key": f"{move['to']}@{move['at']}"}


def notify_room_change(hotel_id: str, r: Reservation, cfg: dict, today: date) -> list[tuple[str, SendResult, str]]:
    """Bericht aan de gast na een kamerwissel, alleen als hij zijn code al kreeg (anders staat de nieuwe kamer
    gewoon in de code-mail). Eén keer per wissel; bij meer wissels kort na elkaar alleen de laatste."""
    if not r.room_moves or r.status == ReservationStatus.CANCELLED or r.departure < today:
        return []
    if not guests.was_sent(hotel_id, r.reservation_id, "access_code"):
        return []
    move = r.room_moves[-1]
    extra = room_change_data(hotel_id, r, move)
    if not extra:
        return []
    step = workflow.Step(step=ROOM_CHANGE, when="after_booking", channels=["email", "whatsapp"])
    label = f"{ROOM_CHANGE} {r.booking_number or r.reservation_id[:8]} {move['from']}>{move['to']}"
    return [(channel, result, f"{label} {channel}")
            for channel, result in deliver(hotel_id, step, r, cfg, key=extra["_key"], extra=extra)]


def code_ready(hotel_id: str, r: Reservation, failed: list[str]) -> bool:
    """Pincode bij Salto maken als ze er nog niet is. Zonder kamer: later opnieuw (stil).
    Andere fout: in het berichtenlog (kanaal salto), max. MAX_ATTEMPTS keer."""
    from hotel_checkin.access import salto
    from hotel_checkin.core.models import Channel
    from hotel_checkin.processes import grant_access

    if r.access_pin:
        return True
    if not workflow.room_paid(r):
        return False  # vaste regel: pas een code als de kamer betaald is (toeristenbelasting mag openstaan)
    if test_mode(hotel_id) and not salto_ready(hotel_id):
        return True  # testomgeving zonder Salto: mail met XXXXXX (zie _rendered)
    if not r.rooms:
        return False
    tries = sum(1 for m in guests.messages_for(hotel_id, r.reservation_id)
                if m["message_type"] == "access_code" and m["channel"] == "salto")
    if tries >= MAX_ATTEMPTS:
        return False
    try:
        grant_access.grant(hotel_id, r)
    except Exception as exc:  # noqa: BLE001 - in het logboek, volgende run opnieuw
        error = f"{type(exc).__name__}: {exc}" if not isinstance(exc, salto.SaltoError) else str(exc)
        guests.log_message(hotel_id, r.reservation_id, "access_code",
                           SendResult(Channel.SALTO, "Salto", False, error=error))
        failed.append(f"access_code salto {r.booking_number or r.reservation_id[:8]} ({error})")
        return False
    return True


def twilio_status(hotel_id: str, reservation_id: str, message_id: str, status: str, error_code: str = "") -> None:
    """Statusmelding van Twilio verwerken. Mislukte WhatsApp: de volgende run stuurt een sms."""
    error = f"Twilio {status}" + (f", code {error_code}" if error_code else "")
    guests.update_message_status(hotel_id, reservation_id, message_id, status, error)
