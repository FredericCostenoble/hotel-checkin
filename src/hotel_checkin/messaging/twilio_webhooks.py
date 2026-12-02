"""Bouwblok: nagaan waar Twilio binnenkomende berichten naartoe stuurt (alleen lezen).

Twilio roept bij een binnenkomende sms het adres "A message comes in" van het nummer op, en bij een WhatsApp het
webhook-adres van de WhatsApp-afzender. Dat zijn twee aparte instellingen in de Twilio Console. Ontbreekt er een,
dan komt het bericht wel bij Twilio binnen maar nooit bij ons (gebeurd met de WhatsApp-afzender, 02/12/2026).
Gebruikt door processes/oversight.py (webhook_problems).
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from hotel_checkin.core import clients
from hotel_checkin.core.config import hotel_setting

TWILIO_API = "https://api.twilio.com/2010-04-01"
SENDERS_API = "https://messaging.twilio.com/v2/Channels/Senders"


def incoming_urls(hotel_id: str, number: str, client: httpx.Client | None = None) -> dict[str, str | None]:
    """Webhook voor binnenkomende berichten op dit nummer (+32...): {"sms": adres, "whatsapp": adres}.
    Leeg ("") = niet ingesteld; None = nummer of afzender niet gevonden bij Twilio."""
    http = client or clients.http()
    sid = hotel_setting(hotel_id, "TWILIO_ACCOUNT_SID")
    auth = (sid, hotel_setting(hotel_id, "TWILIO_AUTH_TOKEN"))
    out: dict[str, str | None] = {"sms": None, "whatsapp": None}
    r = http.get(f"{TWILIO_API}/Accounts/{sid}/IncomingPhoneNumbers.json?PhoneNumber={quote(number)}", auth=auth)
    r.raise_for_status()
    nums = r.json().get("incoming_phone_numbers") or []
    if nums:
        out["sms"] = "" if nums[0].get("messaging_service_sid") else (nums[0].get("sms_url") or "")
    url = f"{SENDERS_API}?Channel=whatsapp&PageSize=50"
    while url:
        r = http.get(url, auth=auth)
        r.raise_for_status()
        d = r.json()
        for s in d.get("senders") or []:
            if str(s.get("sender_id") or "").removeprefix("whatsapp:") == number:
                out["whatsapp"] = ((s.get("webhook") or {}).get("callback_url") or "")
        url = (d.get("meta") or {}).get("next_page_url")
    return out
