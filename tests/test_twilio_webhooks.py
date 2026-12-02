"""Bewaking: binnenkomende sms en WhatsApp moeten bij ons binnenkomen (oversight.webhook_problems)."""

import httpx

from hotel_checkin.processes import oversight

OK = "https://monitor.hotellucca.be/api/twilio/incoming?h=lucca"


def _client(sms_url, wa_url):
    def handler(req: httpx.Request) -> httpx.Response:
        if "IncomingPhoneNumbers" in str(req.url):
            return httpx.Response(200, json={"incoming_phone_numbers": [{"sms_url": sms_url}]})
        return httpx.Response(200, json={"senders": [{"sender_id": "whatsapp:+32460252233",
                                                      "webhook": {"callback_url": wa_url}}], "meta": {}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def _settings(monkeypatch):
    monkeypatch.setattr("hotel_checkin.messaging.twilio_webhooks.hotel_setting", lambda h, k, **kw: "x")


def test_all_ok(monkeypatch):
    _settings(monkeypatch)
    assert oversight.webhook_problems("lucca", client=_client(OK, OK)) == []


def test_whatsapp_sender_without_webhook(monkeypatch):
    _settings(monkeypatch)
    out = oversight.webhook_problems("lucca", client=_client(OK, ""))
    assert len(out) == 1 and out[0].startswith("WhatsApp") and "geen adres" in out[0] and OK in out[0]
