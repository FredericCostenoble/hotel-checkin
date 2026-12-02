"""Proces: een gast (of iemand van het personeel) antwoordt op het nummer van de automatische berichten.

Dat nummer staat niet op de WhatsApp Business-app van het hotel: niemand leest het. Daarom:
1. het bericht gaat per WhatsApp naar de gsm van het hotel ([twilio] doorsturen_whatsapp, anders contact_whatsapp),
   met het WhatsApp-sjabloon incoming_forward (naam, kamer en data als het nummer bij een reservatie hoort, de tekst,
   en een knop die meteen een WhatsApp-gesprek met de gast opent). Zonder goedgekeurd sjabloon of als dat mislukt:
   per mail ([twilio] doorsturen, anders [hotel] email), zoals vroeger;
   De mail heeft een knop die op de gsm van het hotel WhatsApp opent naar het nummer van de gast, met een begroeting in
   zijn taal ([incoming] personeel_begin): het personeel antwoordt zo vanaf het WhatsApp-nummer van het hotel;
2. de afzender krijgt een automatisch antwoord: zijn bericht is doorgestuurd, een collega antwoordt persoonlijk vanaf
   het WhatsApp-nummer van het hotel ([twilio] contact_whatsapp), waar hij het gesprek verder zet (texts/<taal>.toml,
   [incoming] antwoord), hoogstens één keer per REPLY_EVERY per nummer, en niet aan het personeel (de nummers van
   de ontbijt- en schoonmaaklijst);
3. in het berichtenlog van de reservatie (type incoming), zonder de tekst zelf.

Duidelijke spam wordt stil genegeerd (geen mail, geen antwoord), alleen in het log van de Function App (is_spam).
Bij twijfel gaat het bericht wel door: spam is alleen een bericht van een nummer zonder reservatie en buiten het
personeel, met een bekende spamzin of Chinese tekst met een willekeurige code tussen haakjes (verificatiecode-spam,
"原样发送此消息。(ALhmAau18liU)").

Twilio roept /api/twilio/incoming?h=<hotel_id> op (function_app.py); in Twilio in te stellen bij het nummer en de
WhatsApp-afzender ("A message comes in"). Buiten PRD gaan mail en antwoord naar het testadres en -nummer (core/safety.py).
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, date, datetime, timedelta

from hotel_checkin.core.hotels import load_hotel
from hotel_checkin.core.models import Channel, Reservation, ReservationStatus, SendResult
from hotel_checkin.guests import repository as guests

REPLY_EVERY = timedelta(hours=12)
REPLY_STATE = "incoming_reply:{number}"
COUNTRY_LANGUAGE = {"+32": "nl", "+31": "nl", "+33": "fr", "+49": "de", "+43": "de", "+34": "es", "+52": "es",
                    "+54": "es", "+56": "es", "+57": "es", "+51": "es", "+58": "es", "+593": "es", "+598": "es"}  # als de reservatie onbekend is


SPAM_PHRASES = ("原样发送此消息", "原样发送", "请原样回复", "发送此消息")  # "stuur dit bericht ongewijzigd terug"
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_CODE = re.compile(r"[(（][A-Za-z0-9]{6,20}[)）]")


def is_spam(body: str, r: Reservation | None, staff: bool) -> bool:
    """Duidelijke spam? Nooit voor een nummer van een reservatie of van het personeel; bij twijfel niet."""
    if r is not None or staff:
        return False
    text = body or ""
    if any(p in text for p in SPAM_PHRASES):
        return True
    return bool(_CJK.search(text) and _CODE.search(text))


LANGUAGE_NAMES = {"nl": "Nederlands", "fr": "Frans", "en": "Engels", "de": "Duits", "es": "Spaans"}


def _reservation(hotel_id: str, number: str, today: date) -> Reservation | None:
    """De reservatie van dit nummer die nu loopt of het eerst komt (anders de laatste)."""
    found = [r for r in guests.find_by_phone(hotel_id, number) if r.status != ReservationStatus.CANCELLED]
    if not found:
        return None
    coming = sorted((r for r in found if r.departure >= today), key=lambda r: r.arrival)
    return coming[0] if coming else max(found, key=lambda r: r.departure)


def _staff(hotel_id: str, number: str) -> bool:
    """Is dit de gsm van het hotel zelf ([twilio] doorsturen_whatsapp of contact_whatsapp)? Alleen die krijgt geen
    automatisch antwoord en wordt niet naar zichzelf doorgestuurd (geen lus). Andere nummers van het personeel (bv.
    van de ontbijt- of schoonmaaklijst) worden behandeld zoals iedereen (Frederic, 02/12/2026)."""
    from hotel_checkin.checkin.service import normalize_phone

    hotel = load_hotel(hotel_id)
    numbers = [n for n in (_forward_to(hotel), hotel.get("twilio", {}).get("contact_whatsapp")) if n]
    return any(normalize_phone(str(n)) == number for n in numbers)


def _forward_to(hotel: dict) -> str:
    """WhatsApp-nummer van het hotel waar berichten van gasten naartoe gaan (de gsm met de WhatsApp Business-app)."""
    tw = hotel.get("twilio", {})
    return str(tw.get("doorsturen_whatsapp") or tw.get("contact_whatsapp") or "")


def _language(r: Reservation | None, number: str) -> str:
    from hotel_checkin.processes.send_messages import normalize_language

    if r is not None:
        return normalize_language(r.guest.language)
    return next((lang for prefix, lang in COUNTRY_LANGUAGE.items() if number.startswith(prefix)), "en")


def wa_link(number: str, text: str = "") -> str:
    """Link die WhatsApp opent naar dit nummer (wa.me), eventueel met een vooraf ingevulde tekst."""
    from urllib.parse import quote

    digits = "".join(c for c in str(number) if c.isdigit())
    if str(number).strip().startswith("00"):
        digits = digits[2:]
    return f"https://wa.me/{digits}" + (f"?text={quote(text)}" if text else "")


def _fields(hotel_id: str, start: str = "") -> dict[str, str]:
    """Velden uit het hotelbestand, plus whatsapp_link: de wa.me-link naar het WhatsApp-nummer van het hotel (met
    start als begintekst van het gesprek)."""
    from hotel_checkin.messaging import templates

    fields = templates._config_fields(templates.load_hotel_config(hotel_id))
    fields["whatsapp_link"] = wa_link(fields.get("twilio_contact_whatsapp", ""), start)
    return fields


def guest_start(hotel_id: str, language: str, r: Reservation | None) -> str:
    """Begintekst als de gast op de link of knop naar de WhatsApp van het hotel tikt: naam en reservatie, zodat het
    personeel weet wie schrijft ([incoming] gast_begin). Leeg zonder reservatie."""
    from hotel_checkin.messaging import templates

    if r is None:
        return ""
    text = templates.load_texts(hotel_id, language).get("incoming", {}).get("gast_begin", "")
    out = text.format(voornaam=r.guest.first_name or "", achternaam=r.guest.last_name or "",
                      reservatie=r.booking_number or r.reservation_id)
    return " ".join(out.split())


def reply_text(hotel_id: str, language: str, r: Reservation | None = None, whatsapp: bool = False) -> str:
    """Automatisch antwoord als tekst. Per WhatsApp met een titel in het vet ([incoming] antwoord_whatsapp), per sms
    met de hotelnaam vooraan ([incoming] antwoord), want een sms toont geen afzendernaam."""
    from hotel_checkin.messaging import templates

    texts = templates.load_texts(hotel_id, language)["incoming"]
    text = (texts.get("antwoord_whatsapp") if whatsapp else "") or texts["antwoord"]
    return templates._fill(text, _fields(hotel_id, guest_start(hotel_id, language, r)))


def info_sms(hotel_id: str, language: str, r: Reservation | None = None) -> str:
    """Aparte sms na de eerste automatische sms (send_messages.send_reply_info): automatisch bericht, persoonlijk
    contact via WhatsApp van het hotel. Leeg als de tekst ([incoming] info_sms) of het WhatsApp-nummer ontbreekt."""
    from hotel_checkin.messaging import templates

    fields = _fields(hotel_id, guest_start(hotel_id, language, r))
    text = templates.load_texts(hotel_id, language).get("incoming", {}).get("info_sms", "")
    if not text or not fields.get("twilio_contact_whatsapp"):
        return ""
    return templates._fill(text, fields)


def staff_greeting(hotel_id: str, language: str, first_name: str = "") -> str:
    """Begin van het antwoord van het personeel, in de taal van de gast (vooraf ingevuld in WhatsApp)."""
    from hotel_checkin.messaging import templates

    text = templates.load_texts(hotel_id, language).get("incoming", {}).get("personeel_begin", "")
    out = templates._fill(text, _fields(hotel_id) | {"voornaam": first_name.strip()})
    return " ".join(out.replace(" ,", ",").split())


def _mail(hotel_id: str, channel: str, number: str, body: str, media: int, r: Reservation | None,
          language: str = "en", staff: bool = False) -> list[SendResult]:
    from hotel_checkin.messaging import email

    hotel = load_hotel(hotel_id)
    to = hotel.get("twilio", {}).get("doorsturen") or [hotel["hotel"]["email"]]
    to = [to] if isinstance(to, str) else list(to)
    who = number
    if r is not None:
        who += f" ({r.guest.first_name} {r.guest.last_name}, kamer {', '.join(r.rooms) or '?'}, " \
               f"{r.arrival:%d/%m} tot {r.departure:%d/%m})"
    name = "WhatsApp" if channel == "whatsapp" else "Sms"
    p = '<p style="font-family:Arial,sans-serif;font-size:14px;">'
    quote = html.escape(body or "(geen tekst)").replace("\n", "<br>")
    box = "font-family:Arial,sans-serif;font-size:15px;border-left:3px solid #B4BCCC;margin:8px 0;padding:4px 12px;"
    parts = [f"{p}{name} van {html.escape(who)} op het nummer van de automatische berichten:</p>",
             f'<blockquote style="{box}">{quote}</blockquote>']
    if media:
        parts.append(f"{p}Met {media} bijlage(n) (foto, document, ...): die staan alleen in Twilio.</p>")
    # Antwoorden kan niet op het nummer van de automatische berichten: de knop opent WhatsApp (op de gsm van het
    # hotel: de WhatsApp Business-app) naar de gast, met een begroeting in zijn taal die het personeel nog aanpast.
    greeting = "" if staff else staff_greeting(hotel_id, language, r.guest.first_name if r else "")
    button = ("display:inline-block;background:#25D366;color:#ffffff;font-family:Arial,sans-serif;font-size:15px;"
              "font-weight:bold;text-decoration:none;padding:10px 18px;border-radius:6px;")
    parts.append(f'<p><a href="{html.escape(wa_link(number, greeting))}" style="{button}">'
                 f"Antwoorden via WhatsApp</a></p>")
    lang_note = f" De gast krijgt automatisch een antwoord in het {LANGUAGE_NAMES.get(language, language)}." \
        if not staff else ""
    parts.append(f"{p}Open deze mail op de gsm van het hotel en tik op de knop: WhatsApp opent een gesprek met "
                 f"{html.escape(number)} vanaf het WhatsApp-nummer van het hotel. Op dit nummer zelf antwoorden kan "
                 f"niet. Heeft de gast geen WhatsApp? Bel of sms {html.escape(number)}.{lang_note}</p>")
    sender = hotel.get("verzending", {}).get("mail_afzender")
    return [email.send_email(to=t, subject=f"{name} van {who}", html_body="\n".join(parts), sender=sender,
                             hotel_id=hotel_id) for t in to]


FORWARD = "incoming_forward"  # WhatsApp-sjabloon voor het personeel (processes/whatsapp_templates.py)
FORWARD_TEXT_MAX = 700  # Meta: hoogstens 1024 tekens in de hele tekst, plaatsen inbegrepen


def _one_line(text: str, limit: int) -> str:
    """Meta weigert een plaats met een nieuwe regel, tab of meer dan 4 spaties na elkaar."""
    out = " ".join((text or "").split())
    return out if len(out) <= limit else out[: limit - 1].rstrip() + "…"


def _forward_whatsapp(hotel_id: str, channel: str, number: str, body: str, media: int, r: Reservation | None,
                      language: str, staff: bool) -> SendResult | None:
    """Het bericht per WhatsApp-sjabloon naar de gsm van het hotel. None als er geen sjabloon of nummer is (dan mail)."""
    from urllib.parse import quote

    from hotel_checkin.messaging import whatsapp
    from hotel_checkin.processes.send_messages import whatsapp_choice

    to = _forward_to(load_hotel(hotel_id))
    if not to:
        return None
    template, names = whatsapp_choice(hotel_id, FORWARD, "en")
    if not template:
        return None
    who = f"{r.guest.first_name} {r.guest.last_name}, room {', '.join(r.rooms) or '?'}, " \
          f"{r.arrival:%d/%m} to {r.departure:%d/%m} ({number})" if r is not None else number
    text = (body or "").strip() or "(no text)"
    if media:
        text += f" [+{media} attachment(s), only in Twilio]"
    greeting = "" if staff else staff_greeting(hotel_id, language, r.guest.first_name if r else "")
    values = {"kanaal": "WhatsApp" if channel == "whatsapp" else "SMS", "afzender": _one_line(who, 200),
              "bericht": _one_line(text, FORWARD_TEXT_MAX),
              # einde van de knop naar chat.html?n=: nummer van de gast en de begroeting (web/checkin/chat.html)
              "wa_guest": wa_link(number).removeprefix("https://wa.me/") + (f"&t={quote(greeting)}" if greeting else "")}
    variables = {str(i): values.get(k, "") for i, k in enumerate(names, 1)}
    return whatsapp.send_whatsapp_template(hotel_id, to, template, variables)


REPLY = "incoming_reply"  # WhatsApp-sjabloon met de knop "Chat met de receptie" (processes/whatsapp_templates.py)


def _reply(hotel_id: str, channel: str, number: str, language: str, r: Reservation | None) -> SendResult:
    """Automatisch antwoord aan de gast. Per WhatsApp: het goedgekeurde sjabloon incoming_reply, met een echte knop
    naar de WhatsApp van het hotel (chat.html, met naam en reservatie ingevuld). Zonder goedgekeurd sjabloon: vrije
    tekst met de link (mag binnen 24 uur na het bericht van de gast). Per sms: altijd de tekst."""
    from urllib.parse import quote

    from hotel_checkin.messaging import sms, whatsapp
    from hotel_checkin.processes.send_messages import whatsapp_choice

    if channel != "whatsapp":
        return sms.send_sms(hotel_id, number, reply_text(hotel_id, language, r))
    template, names = whatsapp_choice(hotel_id, REPLY, language)
    if template:
        values = {"wa_text": quote(guest_start(hotel_id, language, r))}
        res = whatsapp.send_whatsapp_template(hotel_id, number, template,
                                              {str(i): values.get(k, "") for i, k in enumerate(names, 1)})
        if res.ok:
            return res
        logging.warning("%s: antwoord met knop mislukt (%s), dan als tekst", hotel_id, res.error)
    return whatsapp.send_whatsapp_text(hotel_id, number, reply_text(hotel_id, language, r, whatsapp=True))


def handle(hotel_id: str, channel: str, number: str, body: str, media: int = 0, now: datetime | None = None) -> dict:
    """Een binnenkomend bericht verwerken. channel: "whatsapp" of "sms"; number: +32..."""
    from hotel_checkin.core import clock
    from hotel_checkin.processes.send_messages import phone_enabled

    now = now or datetime.now(UTC)
    # De vooraf ingevulde tekst van de QR-code ("Mijn verblijf"): de link terugsturen, niet doorsturen naar het hotel
    from hotel_checkin.processes import find_stay

    kw = find_stay.keyword_language(hotel_id, body) if phone_enabled(hotel_id) and not _staff(hotel_id, number) else None
    if kw:
        res = find_stay.reply_request(hotel_id, channel, number, kw, now=now)
        return {"forwarded": False, "replied": res["replied"], "reservation": ",".join(res.get("reservations", [])),
                "stay_link": res["status"]}
    r = _reservation(hotel_id, number, clock.today(hotel_id))
    staff = _staff(hotel_id, number)
    if is_spam(body, r, staff):
        logging.warning("%s: %s van %s als spam genegeerd (niet doorgestuurd, geen antwoord): %r",
                        hotel_id, channel, number, (body or "")[:200])
        return {"forwarded": False, "replied": False, "reservation": "", "spam": True}
    language = _language(r, number)
    wa = None if staff else _forward_whatsapp(hotel_id, channel, number, body, media, r, language, staff)
    if wa is not None and wa.ok:
        mails, how = [], "per WhatsApp naar het hotel"
    else:
        if wa is not None:
            logging.warning("%s: doorsturen per WhatsApp mislukt (%s), dan per mail", hotel_id, wa.error)
        mails, how = _mail(hotel_id, channel, number, body, media, r, language, staff), "per mail naar het hotel"
    forwarded = (wa is not None and wa.ok) or (bool(mails) and all(m.ok for m in mails))
    out = {"forwarded": forwarded, "replied": False, "reservation": r.reservation_id if r else "",
           "via": "whatsapp" if wa is not None and wa.ok else "email"}
    if r is not None:
        guests.log_message(hotel_id, r.reservation_id, "incoming",
                           SendResult(Channel(channel), number, True),
                           note=f"bericht van de gast, {how} doorgestuurd"
                                if forwarded else "bericht van de gast, doorsturen mislukt")
    if not forwarded:
        logging.error("%s: %s van %s niet doorgestuurd: %s", hotel_id, channel, number,
                      "; ".join(m.error or "" for m in mails))
    if staff or not phone_enabled(hotel_id):
        return out
    key = REPLY_STATE.format(number=number)
    last = guests.get_state(hotel_id, key)
    if last and now - datetime.fromisoformat(last) < REPLY_EVERY:
        return out
    res = _reply(hotel_id, channel, number, _language(r, number), r)
    if res.ok:
        guests.set_state(hotel_id, key, now.isoformat())
    out["replied"] = res.ok
    return out
