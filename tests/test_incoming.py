"""Antwoorden van gasten op het nummer van de automatische berichten (processes/incoming.py)."""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import azure.functions as func
import pytest

from hotel_checkin.core.models import Channel, Guest, Reservation, SendResult
from hotel_checkin.guests import repository as repo
from hotel_checkin.processes import incoming

NOW = datetime(2026, 11, 11, 20, 0)


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    repo.use_memory_store()
    sent = {"mail": [], "wa": [], "sms": []}
    monkeypatch.setattr("hotel_checkin.messaging.email.send_email",
                        lambda to, subject, html_body, **k: sent["mail"].append((to, subject, html_body))
                        or SendResult(Channel.EMAIL, to, True))
    monkeypatch.setattr("hotel_checkin.messaging.whatsapp.send_whatsapp_text",
                        lambda h, to, text, **k: sent["wa"].append((to, text)) or SendResult(Channel.WHATSAPP, to, True))
    monkeypatch.setattr("hotel_checkin.messaging.sms.send_sms",
                        lambda h, to, text, **k: sent["sms"].append((to, text)) or SendResult(Channel.SMS, to, True))
    monkeypatch.setattr("hotel_checkin.processes.send_messages.phone_enabled", lambda h: True)
    monkeypatch.setattr("hotel_checkin.core.clock.today", lambda h: date(2026, 11, 11))
    return sent


def test_forward_and_reply_once(setup):
    r = Reservation("lucca", "R1", Guest("Marie", "Dupont", "m@example.com", "+33612345678", "fr"),
                    date(2026, 11, 20), date(2026, 11, 22), rooms=["14"])
    repo.save_reservation(r)
    out = incoming.handle("lucca", "whatsapp", "+33612345678", "Peut-on garer la voiture ?", now=NOW)
    assert out == {"forwarded": True, "replied": True, "reservation": "R1", "via": "email"}
    to, subject, body = setup["mail"][0]
    assert to == "info@hotellucca.be" and "Marie Dupont" in subject and "kamer 14" in subject
    assert "garer la voiture" in body
    # knop in de mail: WhatsApp naar de gast, met een begroeting in zijn taal
    assert 'href="https://wa.me/33612345678?text=Bonjour%20Marie%2C%20ici%20Hotel%20Lucca.' in body
    assert "Antwoorden via WhatsApp" in body and "antwoord in het Frans" in body
    reply = setup["wa"][0][1]
    assert reply.startswith("*Merci pour votre message*") and "Ce numéro envoie uniquement" in reply and "https://wa.me/32478083049" in reply
    assert "+32 478 08 30 49" not in reply and "Hotel Lucca :" not in reply
    assert [m["message_type"] for m in repo.messages_for("lucca", "R1")] == ["incoming"]
    # tweede bericht kort daarna: wel doorgestuurd, geen tweede antwoord
    out = incoming.handle("lucca", "whatsapp", "+33612345678", "Merci", now=NOW + timedelta(hours=1))
    assert out["forwarded"] and not out["replied"] and len(setup["wa"]) == 1 and len(setup["mail"]) == 2


def test_unknown_number_by_sms(setup):
    out = incoming.handle("lucca", "sms", "+491511234567", "Hallo", now=NOW)
    assert out["reservation"] == "" and out["replied"]
    assert "Diese Nummer sendet nur" in setup["sms"][0][1] and not setup["wa"]


def test_staff_list_number_is_treated_like_anyone(setup, monkeypatch):
    """Een nummer van de schoonmaaklijst krijgt gewoon het automatische antwoord; alleen de hotel-gsm niet."""
    from hotel_checkin.core import hotels

    orig = hotels.load_hotel
    monkeypatch.setattr(incoming, "load_hotel",
                        lambda h: orig(h) | {"kuislijst": {"whatsapp": ["0470 12 34 56"]}})
    out = incoming.handle("lucca", "whatsapp", "+32470123456", "ok", now=NOW)
    assert out["forwarded"] and out["replied"]
    assert 'href="https://wa.me/32470123456?text=' in setup["mail"][0][2]


def test_unknown_number_greeting_without_name(setup):
    incoming.handle("lucca", "whatsapp", "+447700900123", "Hi", now=NOW)
    assert "?text=Hello%2C%20this%20is%20Hotel%20Lucca." in setup["mail"][0][2]


def test_wa_link():
    assert incoming.wa_link("+32 478 08 30 49") == "https://wa.me/32478083049"
    assert incoming.wa_link("0032478083049") == "https://wa.me/32478083049"


def test_route_needs_twilio_signature(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import function_app as fa

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    calls = []
    monkeypatch.setattr(incoming, "handle", lambda *a: calls.append(a))
    fn = fa.twilio_incoming.build().get_user_function()
    url = "https://x.example/api/twilio/incoming?h=lucca"
    body = b"From=whatsapp%3A%2B32470000000&Body=Hallo&NumMedia=0"
    bad = func.HttpRequest("POST", url, params={"h": "lucca"}, body=body, headers={"X-Twilio-Signature": "x"})
    assert fn(bad).status_code == 403 and not calls
    import base64
    import hashlib
    import hmac

    params = {"From": "whatsapp:+32470000000", "Body": "Hallo", "NumMedia": "0"}
    data = url + "".join(k + params[k] for k in sorted(params))
    sig = base64.b64encode(hmac.new(b"token", data.encode(), hashlib.sha1).digest()).decode()
    ok = func.HttpRequest("POST", url, params={"h": "lucca"}, body=body, headers={"X-Twilio-Signature": sig})
    res = fn(ok)
    assert res.status_code == 200 and calls == [("lucca", "whatsapp", "+32470000000", "Hallo", 0)]


def test_spam_is_dropped(setup):
    out = incoming.handle("lucca", "sms", "+8618668762813", "原样发送此消息。(ALhmAau18liU)", now=NOW)
    assert out["spam"] and not out["forwarded"] and not out["replied"]
    assert not setup["mail"] and not setup["sms"] and not setup["wa"]


def test_spam_rule_only_when_clear():
    # Chinese tekst zonder code, of een code zonder Chinese tekst: twijfel, dus doorsturen
    assert not incoming.is_spam("你好，我们明天到达", None, False)
    assert not incoming.is_spam("Booking ref (ABC12345)", None, False)
    assert incoming.is_spam("请回复 (Xy7Kq2Lm9P)", None, False)
    # nummer van een reservatie of van het personeel: altijd doorsturen
    r = Reservation("lucca", "R9", Guest("Li", "Wei", "l@example.com", "+8613800000000", "en"),
                    date(2026, 11, 20), date(2026, 11, 22))
    assert not incoming.is_spam("原样发送此消息。(ALhmAau18liU)", r, False)
    assert not incoming.is_spam("原样发送此消息。(ALhmAau18liU)", None, True)


def test_forward_by_whatsapp_to_the_hotel(setup, monkeypatch):
    """Met een goedgekeurd sjabloon gaat het bericht per WhatsApp naar de gsm van het hotel, niet per mail."""
    monkeypatch.setattr("hotel_checkin.processes.send_messages.whatsapp_choice",
                        lambda h, s, lang: ("HXF", ("kanaal", "afzender", "bericht", "wa_guest")))
    tpl = []
    monkeypatch.setattr("hotel_checkin.messaging.whatsapp.send_whatsapp_template",
                        lambda h, to, sid, variables, **k: tpl.append((to, sid, variables))
                        or SendResult(Channel.WHATSAPP, to, True))
    r = Reservation("lucca", "R2", Guest("Marie", "Dupont", "m@example.com", "+33612345678", "fr"),
                    date(2026, 11, 20), date(2026, 11, 22), rooms=["14"])
    repo.save_reservation(r)
    out = incoming.handle("lucca", "sms", "+33612345678", "Peut-on\ngarer   la voiture ?", media=1, now=NOW)
    assert out["forwarded"] and out["via"] == "whatsapp" and not setup["mail"]
    to, sid, v = tpl[0]
    assert to == "+32 478 08 30 49" and sid == "HXF"
    assert v["1"] == "SMS" and v["2"] == "Marie Dupont, room 14, 20/11 to 22/11 (+33612345678)"
    assert v["3"] == "Peut-on garer la voiture ? [+1 attachment(s), only in Twilio]"
    assert v["4"].startswith("33612345678&t=Bonjour%20Marie")
    assert "per WhatsApp naar het hotel" in repo.messages_for("lucca", "R2")[0]["note"]
    assert setup["sms"]  # de gast krijgt nog altijd het automatische antwoord


def test_forward_falls_back_to_mail(setup, monkeypatch):
    monkeypatch.setattr("hotel_checkin.processes.send_messages.whatsapp_choice",
                        lambda h, s, lang: ("HXF", ("kanaal", "afzender", "bericht", "wa_guest")))
    monkeypatch.setattr("hotel_checkin.messaging.whatsapp.send_whatsapp_template",
                        lambda h, to, sid, variables, **k: SendResult(Channel.WHATSAPP, to, False, error="63016"))
    out = incoming.handle("lucca", "whatsapp", "+491511234567", "Hallo", now=NOW)
    assert out["forwarded"] and out["via"] == "email" and setup["mail"]


def test_hotel_phone_is_staff(setup):
    """Antwoordt de gsm van het hotel op het doorgestuurde bericht: geen automatisch antwoord, geen lus."""
    out = incoming.handle("lucca", "whatsapp", "+32478083049", "ok", now=NOW)
    assert not out["replied"] and not setup["wa"]


def test_reply_with_button_when_template_approved(setup, monkeypatch):
    """Met een goedgekeurd sjabloon incoming_reply: het antwoord is een WhatsApp met een knop, niet de tekst."""
    def choice(h, step, lang):
        return ("HXR", ("wa_text",)) if step == "incoming_reply" else (None, ())
    monkeypatch.setattr("hotel_checkin.processes.send_messages.whatsapp_choice", choice)
    tpl = []
    monkeypatch.setattr("hotel_checkin.messaging.whatsapp.send_whatsapp_template",
                        lambda h, to, sid, variables, **k: tpl.append((to, sid, variables))
                        or SendResult(Channel.WHATSAPP, to, True))
    r = Reservation("lucca", "R3", Guest("Jan", "Peeters", "j@example.com", "+32470555666", "nl"),
                    date(2026, 11, 20), date(2026, 11, 22), rooms=["14"], booking_number="CPB-1-9")
    repo.save_reservation(r)
    out = incoming.handle("lucca", "whatsapp", "+32470555666", "Hallo", now=NOW)
    assert out["replied"] and not setup["wa"]
    assert tpl == [("+32470555666", "HXR", {"1": "Hallo%2C%20ik%20ben%20Jan%20Peeters%20%28reservatie%20CPB-1-9%29."})]
