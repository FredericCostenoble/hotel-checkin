"""Azure Functions (Python v2-model): dunne wrappers rond de processen en bouwblokken.

De Lighthouse-robot zelf (headless browser) draait als Azure Container Apps Job
(src/hotel_checkin/robot.py), niet in deze Function App.

Ook de API van het check-in-formulier draait hier (de pagina's zelf staan in Static Web Apps):
    GET  /api/checkin/{token}
    POST /api/checkin/{token}   body: {"email", "phone", "backup_email", "backup_phone", "language", "no_marketing"}
Toegelaten herkomst (CORS) wordt in Azure ingesteld, zie infra/main.bicep.

Opvolgpagina (bevat gastgegevens): /monitor/ en /api/monitor/..., alleen na aanmelden met een
Microsoft-account (ingebouwde login van Azure, zie infra/README.md). Zonder die login
(instelling ADMIN_AUTH leeg) blijft de opvolgpagina dicht.

Routes staan volledig uitgeschreven (routePrefix is leeg in host.json). /admin (ook in /api/admin) is in Azure
Functions gereserveerd, daarom /monitor/.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
from pathlib import Path

import azure.functions as func

from hotel_checkin.admin import cloud_robot
from hotel_checkin.admin import service as admin
from hotel_checkin.checkin import service as checkin
from hotel_checkin.core.hotels import list_hotels

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


@app.route(route="api/health", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def health(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse("ok")


def _json(status: int, obj) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(obj), status_code=status, mimetype="application/json",
        headers={"Cache-Control": "no-store"},
    )


@app.route(route="api/checkin/{token}", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def get_checkin(req: func.HttpRequest) -> func.HttpResponse:
    data = checkin.form_data(req.route_params.get("token", ""), visit=req.params.get("v") == "1")
    return _json(200, data) if data else _json(404, {"error": "not_found"})


@app.route(route="api/checkin/{token}", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def post_checkin(req: func.HttpRequest) -> func.HttpResponse:
    try:
        p = req.get_json()
    except ValueError:
        return _json(400, {"ok": False, "errors": {"body": "invalid"}})
    if not isinstance(p, dict):
        return _json(400, {"ok": False, "errors": {"body": "invalid"}})
    ok, errors = checkin.submit(req.route_params.get("token", ""), p)
    return _json(200 if ok else 400, {"ok": ok, "errors": errors})


def _find_hotel(req: func.HttpRequest) -> str | None:
    from hotel_checkin.core.hotels import list_hotels

    h = req.route_params.get("hotel", "")
    return h if h in list_hotels() else None


@app.route(route="api/find/{hotel}", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def get_find(req: func.HttpRequest) -> func.HttpResponse:
    """Pagina na de QR-code ter plaatse (web/checkin/find.html): hotelgegevens en de WhatsApp-link."""
    from hotel_checkin.processes import find_stay

    hotel = _find_hotel(req)
    if not hotel:
        return _json(404, {"error": "not_found"})
    return _json(200, find_stay.page_info(hotel, (req.params.get("lang") or "en")[:2].lower()))


@app.route(route="api/find/{hotel}", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def post_find(req: func.HttpRequest) -> func.HttpResponse:
    """De gast vraagt de link naar zijn verblijfspagina opnieuw (processes/find_stay.py)."""
    from hotel_checkin.processes import find_stay

    hotel = _find_hotel(req)
    if not hotel:
        return _json(404, {"error": "not_found"})
    try:
        p = req.get_json()
    except ValueError:
        p = None
    if not isinstance(p, dict):
        return _json(400, {"status": "invalid"})
    client = (req.headers.get("x-forwarded-for") or req.headers.get("x-client-ip") or "").split(",")[0].strip()
    client = client.rsplit(":", 1)[0] if client.count(":") == 1 else client  # IPv4 met poort
    res = find_stay.request(hotel, str(p.get("method", "")), str(p.get("value", "")), str(p.get("departure", "")),
                            client=client)
    return _json(429 if res["status"] == "limit" else 400 if res["status"] == "invalid" else 200, res)


def _token_post(req: func.HttpRequest) -> tuple[str, dict]:
    try:
        p = req.get_json()
    except ValueError:
        p = {}
    return req.route_params.get("token", ""), p if isinstance(p, dict) else {}


@app.route(route="api/checkin/{token}/unlock", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def post_unlock(req: func.HttpRequest) -> func.HttpResponse:
    """Gast-app: deur openen (voordeur of eigen kamer). De server beslist of het mag (processes/guest_unlock.py)."""
    token, p = _token_post(req)
    ok, reason = checkin.unlock(token, str(p.get("door") or ""))
    status = 200 if ok else 404 if reason == "not_found" else 429 if reason == "too_many" else 502 if reason == "failed" else 403
    return _json(status, {"ok": ok, "reason": reason})


@app.route(route="api/checkin/{token}/doors", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def get_doors(req: func.HttpRequest) -> func.HttpResponse:
    """Gast-app: toestand van de deuren (vergrendeld, bereikbaar), alleen tijdens het verblijf."""
    try:
        doors = checkin.door_status(req.route_params.get("token", ""))
    except Exception:  # noqa: BLE001 - de app toont dan gewoon geen toestand
        logging.exception("toestand van de deuren niet gelezen")
        doors = None
    return _json(200, {"doors": doors or {}})


@app.route(route="api/checkin/{token}/pay", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def post_pay(req: func.HttpRequest) -> func.HttpResponse:
    """Gast-app: de gast klikte op Betalen; Lighthouse meteen opnieuw laten lezen (processes/guest_payment.py)."""
    token, _ = _token_post(req)
    try:
        checkin.pay_started(token)
    except Exception:  # noqa: BLE001 - de gast betaalt toch; de volgende robotrun leest het
        logging.exception("nalezing na Betalen niet gevraagd")
    return _json(200, {"ok": True})


@app.route(route="api/twilio/status", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def twilio_status(req: func.HttpRequest) -> func.HttpResponse:
    """Twilio meldt of een WhatsApp of sms afgeleverd is. Alleen met een geldige handtekening van Twilio."""
    from urllib.parse import parse_qsl

    from hotel_checkin.messaging._twilio import public_urls, valid_signature
    from hotel_checkin.processes import send_messages

    hotel, rid, mid = req.params.get("h", ""), req.params.get("r", ""), req.params.get("m", "")
    form = dict(parse_qsl(req.get_body().decode("utf-8", "replace"), keep_blank_values=True))
    if hotel not in list_hotels() or not valid_signature(hotel, public_urls(req.url, dict(req.headers)), form, req.headers.get("X-Twilio-Signature", "")):
        return func.HttpResponse(status_code=403)
    status = form.get("MessageStatus", "")
    if status in ("delivered", "read", "undelivered", "failed"):
        send_messages.twilio_status(hotel, rid, mid, status, form.get("ErrorCode", ""))
    return func.HttpResponse(status_code=204)


@app.route(route="api/twilio/incoming", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def twilio_incoming(req: func.HttpRequest) -> func.HttpResponse:
    """Een gast antwoordt per WhatsApp of sms op het nummer van de automatische berichten (processes/incoming.py).
    Alleen met een geldige handtekening van Twilio. Antwoord aan Twilio: een leeg TwiML-antwoord."""
    from urllib.parse import parse_qsl

    from hotel_checkin.messaging._twilio import public_urls, valid_signature
    from hotel_checkin.processes import incoming

    hotel = req.params.get("h", "")
    form = dict(parse_qsl(req.get_body().decode("utf-8", "replace"), keep_blank_values=True))
    if hotel not in list_hotels() or not valid_signature(hotel, public_urls(req.url, dict(req.headers)), form, req.headers.get("X-Twilio-Signature", "")):
        return func.HttpResponse(status_code=403)
    sender = form.get("From", "")
    channel = "whatsapp" if sender.startswith("whatsapp:") else "sms"
    try:
        incoming.handle(hotel, channel, sender.removeprefix("whatsapp:"), form.get("Body", ""),
                        int(form.get("NumMedia", "0") or 0))
    except Exception:
        import logging

        logging.exception("binnenkomend bericht niet verwerkt")
    return func.HttpResponse("<Response></Response>", mimetype="text/xml")


@app.route(route="api/twilio/voice", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
def twilio_voice(req: func.HttpRequest) -> func.HttpResponse:
    """Oproep op het Twilio-nummer: doorschakelen naar het hotel, of 's avonds naar het noodnummer
    (processes/call_forward.py). Alleen met een geldige handtekening van Twilio. Bij een fout antwoordt Twilio met
    de vaste TwiML Bin van het nummer ("Primary handler fails")."""
    from urllib.parse import parse_qsl

    from hotel_checkin.messaging import voice
    from hotel_checkin.messaging._twilio import public_urls, valid_signature
    from hotel_checkin.processes import call_forward

    hotel = req.params.get("h", "")
    form = dict(parse_qsl(req.get_body().decode("utf-8", "replace"), keep_blank_values=True))
    if hotel not in list_hotels() or not valid_signature(hotel, public_urls(req.url, dict(req.headers)), form, req.headers.get("X-Twilio-Signature", "")):
        return func.HttpResponse(status_code=403)
    return func.HttpResponse(voice.forward_twiml(call_forward.number(hotel)), mimetype="text/xml")


@app.route(route="api/lists/{hotel}/{kind}/{day}/{expires}/{sig}/{name}", methods=["GET"],
           auth_level=func.AuthLevel.ANONYMOUS)
def list_pdf(req: func.HttpRequest) -> func.HttpResponse:
    """Pdf van de ontbijt- of schoonmaaklijst voor de WhatsApp aan het personeel. Twilio haalt ze op bij het
    versturen. Alleen met een geldige handtekening en niet vervallen (processes/daily_lists.py, pdf_path)."""
    from hotel_checkin.processes import daily_lists

    p = req.route_params
    if p.get("hotel") not in list_hotels():
        return func.HttpResponse(status_code=404)
    found = daily_lists.pdf_for_link(p["hotel"], p.get("kind", ""), p.get("day", ""), p.get("expires", ""),
                                     p.get("sig", ""))
    if found is None:
        return func.HttpResponse(status_code=404)
    name, content = found
    return func.HttpResponse(content, mimetype="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"})


# ---------------------------------------------------------------- testpagina (mock-reservaties, nooit in PRD)


def _demo_api(req: func.HttpRequest, hotel: str) -> func.HttpResponse:
    """Testpagina (web/admin/demo.html, processes/demo.py). GET: keuzes en mock-reservaties. POST ?action=
    create (body: gegevens), step (id, step), pay (id), restart (id), delete (id)."""
    from hotel_checkin.processes import demo

    if req.method == "GET":
        body = {}
    else:
        try:
            body = req.get_json() or {}
        except ValueError:
            body = {}
    status, data = demo.api(hotel, req.method, req.params.get("action", ""), body, _admin_user(req) or "")
    return _json(status, data)


_PAY_PAGE = """<!doctype html><html lang="nl"><head><meta charset="utf-8"><meta name="viewport"
content="width=device-width,initial-scale=1"><title>Betalen (demo)</title><style>body{{font-family:system-ui,sans-serif;
background:#F4F5F8;color:#2B2F38;margin:0;padding:24px}}.c{{max-width:420px;margin:40px auto;background:#fff;border-radius:14px;
padding:28px;box-shadow:0 2px 12px rgba(0,0,0,.08)}}h1{{font-size:22px;margin:0 0 6px}}.a{{font-size:34px;font-weight:800;
margin:18px 0}}.d{{background:#3D2700;color:#F2B544;font-weight:800;font-size:12px;letter-spacing:.1em;padding:3px 8px;
border-radius:6px;display:inline-block}}button,a.b{{display:block;width:100%;box-sizing:border-box;text-align:center;
background:#5C6478;color:#fff;border:0;border-radius:10px;padding:14px;font-size:16px;font-weight:700;cursor:pointer;
text-decoration:none;margin-top:10px}}.m{{color:#6B7280;font-size:14px}}</style></head><body><div class="c">
<span class="d">DEMO</span><h1>{title}</h1><div class="m">{sub}</div>{body}</div></body></html>"""


@app.route(route="api/demo/pay/{token}", methods=["GET", "POST"], auth_level=func.AuthLevel.ANONYMOUS)
def demo_pay(req: func.HttpRequest) -> func.HttpResponse:
    """Demo-betaalpagina voor mock-reservaties (in plaats van de betaallink van Lighthouse). Nooit in PRD."""
    from html import escape

    from hotel_checkin.messaging import templates
    from hotel_checkin.processes import demo
    from hotel_checkin.processes.send_messages import money

    r = demo.by_token(req.route_params.get("token", ""))
    if r is None:
        return func.HttpResponse("Not found", status_code=404)
    app_link = templates.checkin_link(r.hotel_id, r.token or "", r.guest.language)
    back = f'<a class="b" href="{escape(app_link)}">Naar mijn verblijf</a>'
    sub = escape(f"Reservatie {r.booking_number}, {r.guest.first_name} {r.guest.last_name}")
    if req.method == "POST":
        try:
            demo.simulate_payment(r.hotel_id, r.reservation_id, "", via="page")
        except demo.DemoError:
            pass
        html = _PAY_PAGE.format(title="Betaling ontvangen", sub=sub,
                                body='<p>Bedankt! Dit was een demo: er werd niets aangerekend.</p>' + back)
    elif r.paid is True or (r.open_amount or 0) <= 0.004:
        html = _PAY_PAGE.format(title="Alles is betaald", sub=sub, body=back)
    else:
        html = _PAY_PAGE.format(title="Betalen", sub=sub, body=(
            f'<div class="a">{escape(money(r.open_amount))}</div><form method="post"><button type="submit">'
            'Betalen (demo, er wordt niets aangerekend)</button></form>'
            '<p class="m">In het echt opent hier de beveiligde betaalpagina van Saferpay (via Lighthouse).</p>'))
    return func.HttpResponse(html, mimetype="text/html", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- opvolgpagina

ADMIN_WEB = Path(__file__).parent / "web" / "admin"


def _admin_user(req: func.HttpRequest) -> str | None:
    """Aangemelde gebruiker volgens de ingebouwde login van Azure, anders None.

    Azure verwijdert X-MS-*-headers die van buiten komen; ze zijn dus alleen aanwezig na aanmelden.
    """
    if os.environ.get("ADMIN_AUTH") != "easyauth":
        return None
    return req.headers.get("x-ms-client-principal-name") or None


def _login_redirect() -> func.HttpResponse:
    return func.HttpResponse(status_code=302, headers={
        "Location": "/.auth/login/aad?post_login_redirect_uri=/monitor/"})


@app.route(route="monitor/{*path}", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def admin_page(req: func.HttpRequest) -> func.HttpResponse:
    if not _admin_user(req):
        return _login_redirect()
    rel = req.route_params.get("path") or "index.html"
    if rel.startswith("demo") and os.environ.get("APP_ENV", "").lower() == "prd":
        return func.HttpResponse("Not found", status_code=404)  # testpagina: nooit in PRD
    file = (ADMIN_WEB / rel).resolve()
    if not file.is_relative_to(ADMIN_WEB.resolve()) or not file.is_file():
        return func.HttpResponse("Not found", status_code=404)
    return func.HttpResponse(file.read_bytes(), mimetype=mimetypes.guess_type(file.name)[0],
                             headers={"Cache-Control": "no-store"})


@app.route(route="monitor", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def admin_root(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse(status_code=302, headers={"Location": "/monitor/"})


@app.route(route="api/monitor/hotels", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def admin_hotels(req: func.HttpRequest) -> func.HttpResponse:
    if not _admin_user(req):
        return _json(401, {"error": "login"})
    return _json(200, admin.hotels())


@app.route(route="api/monitor/{hotel}/{what}", methods=["GET", "POST", "DELETE"], auth_level=func.AuthLevel.ANONYMOUS)
def admin_api(req: func.HttpRequest) -> func.HttpResponse:
    if not _admin_user(req):
        return _json(401, {"error": "login"})
    if req.method != "GET" and req.headers.get("x-monitor") != "1":
        # Bescherming tegen CSRF: alleen de monitor zelf stuurt deze kop mee (zie web/admin/admin.js)
        return _json(403, {"error": "csrf"})
    hotel, what = req.route_params["hotel"], req.route_params["what"]
    if hotel not in list_hotels():
        return _json(404, {"error": "hotel"})
    if what == "demo":
        return _demo_api(req, hotel)
    if req.method == "GET" and what == "reservations":
        return _json(200, admin.list_request(hotel, what, req.params))
    if req.method == "GET" and what == "planboard":
        # Planbord van de eigen Reservation Manager (alleen lezen), ?start=JJJJ-MM-DD&days=21
        from hotel_checkin.admin import planboard

        try:
            return _json(200, planboard.view(hotel, req.params.get("start", ""), int(req.params.get("days") or 21)))
        except ValueError:
            return _json(400, {"error": "start"})
    if req.method == "GET" and what == "channel":
        # Reservaties uit de Channel Manager met de verschillen tegenover de Reservation Manager
        from hotel_checkin.processes import cm_import

        return _json(200, cm_import.overview(hotel))
    if req.method == "POST" and what == "planboard":
        # Planbord wijzigen: label aan/uit, buiten dienst (admin/planboard.py edit)
        from hotel_checkin.admin import planboard

        try:
            return _json(200, planboard.edit(hotel, req.get_json(), _admin_user(req) or ""))
        except ValueError as exc:
            return _json(400, {"error": str(exc)})
    if what == "preview" and req.method == "POST":
        # Voorbeeldmail voor een stap (tabblad Workflow)
        try:
            return _json(200, admin.workflow_preview(hotel, req.get_json()))
        except ValueError:
            return _json(400, {"error": "json"})
    if what == "secrets":
        # Pagina Technisch: geheimen in Key Vault, alleen met een rol op de Key Vault (admin/secrets.py)
        from hotel_checkin.admin import secrets

        level = secrets.access(req.headers.get("x-ms-client-principal-id", ""))
        if not level:
            return _json(403, {"error": "rights"})
        if req.method == "GET" and req.params.get("name"):
            value = secrets.reveal(hotel, req.params["name"])
            return _json(200 if value is not None else 404, {"value": value})
        if req.method == "GET":
            return _json(200, {"access": level, "secrets": secrets.list_secrets(hotel)})
        if req.method == "POST":
            if level != "write":
                return _json(403, {"error": "rights"})
            try:
                body = req.get_json()
            except ValueError:
                return _json(400, {"error": "json"})
            ok = secrets.save(hotel, str(body.get("name", "")), str(body.get("value", "")), _admin_user(req) or "")
            return _json(200 if ok else 400, {"ok": ok})
    if what == "settings":
        # Tabblad Hotel (instellingenpagina): lezen, wijzigen of terug naar het hotelbestand
        if req.method == "GET":
            return _json(200, admin.settings_view(hotel))
        if req.method == "POST" and req.params.get("action") == "reset":
            return _json(200, admin.settings_reset(hotel))
        if req.method == "POST":
            try:
                body = req.get_json()
            except ValueError:
                return _json(400, {"error": "json"})
            # ?only=sectie,sectie: alleen die secties bewaren (knop per sectie in de monitor)
            only = [x for x in req.params.get("only", "").split(",") if x] or None
            ok, data = admin.settings_save(hotel, body, _admin_user(req) or "", only)
            return _json(200 if ok else 400, data)
    if what == "workflow":
        # Tabblad Workflow: lezen, wijzigen (met wie en wanneer) of terug naar de standaard
        if req.method == "GET":
            return _json(200, admin.workflow_view(hotel))
        if req.method == "POST" and req.params.get("action") == "reset":
            return _json(200, admin.workflow_reset(hotel))
        if req.method == "POST":
            try:
                body = req.get_json()
            except ValueError:
                return _json(400, {"error": "json"})
            ok, data = admin.workflow_save(hotel, body, _admin_user(req) or "")
            return _json(200 if ok else 400, data)
    if what == "whatsapp":
        # Tabblad WhatsApp: sjablonen lezen (met de status van wat nog wacht), tekst bewaren of herstellen, indienen
        try:
            body = req.get_json() if req.get_body() else None
        except ValueError:
            body = None
        status, data = admin.whatsapp(hotel, req.method, dict(req.params), body, _admin_user(req) or "")
        return _json(status, data)
    if what == "repair":
        # Lighthouse veranderd: wat er aan de hand is (GET) en, op TST, de geteste versie naar PRD zetten (POST)
        from hotel_checkin.processes import repair

        if req.method == "POST":
            ok, message = repair.promote(hotel, _admin_user(req))
            return _json(200 if ok else 400, {"ok": ok, "message": message})
        from hotel_checkin.processes import oversight

        s = repair.status(hotel)
        s["may_promote"] = repair.allowed(hotel, _admin_user(req))
        s["tst_url"] = repair.tst_url()
        s["banner"] = oversight.monitor_banner(hotel, s)
        return _json(200, s)
    if what == "evidence" and req.method == "GET":
        # Zelftest van Lighthouse: toestand en bewaarde pagina's (bewijs). ?key=... = die pagina downloaden
        from hotel_checkin.guests import repository as guests
        from hotel_checkin.processes import pms_health

        key = req.params.get("key", "")
        if not key:
            return _json(200, {"health": pms_health.state(hotel), "evidence": guests.evidence_list(hotel)})
        content = guests.get_evidence(hotel, key)
        if content is None:
            return _json(404, {"error": "not_found"})
        return func.HttpResponse(content.encode("utf-8"), headers={
            "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="lighthouse-{key}.html.txt"'})
    if what in ("lists", "list-xlsx", "list-pdf"):
        # Tabbladen Ontbijt en Kuis: ?kind=breakfast|cleaning. GET = bewaarde lijsten; POST &day=JJJJ-MM-DD[&send=1]
        # = (opnieuw) maken en eventueel versturen; list-xlsx&day=... = de Excel downloaden
        from datetime import date

        from hotel_checkin.messaging import lists
        from hotel_checkin.processes import daily_lists

        kind = req.params.get("kind", "")
        if kind not in daily_lists.KINDS:
            return _json(400, {"error": "kind"})
        if what == "list-xlsx" and req.method == "GET":
            data = admin.daily_list(hotel, kind, req.params.get("day", ""))
            if not data:
                return _json(404, {"error": "not_found"})
            name = lists.file_name(data, admin.hotel_name(hotel))
            return func.HttpResponse(lists.xlsx(data, admin.hotel_name(hotel)), headers={
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
        if what == "list-pdf" and req.method == "GET":
            # Knop PDF bij het voorbeeld van de lijst (monitor)
            data = admin.daily_list(hotel, kind, req.params.get("day", ""))
            if not data:
                return _json(404, {"error": "not_found"})
            return func.HttpResponse(lists.pdf(data, admin.hotel_name(hotel)), mimetype="application/pdf", headers={
                "Content-Disposition": f'attachment; filename="{lists.pdf_name(data)}"', "Cache-Control": "no-store"})
        if what == "lists" and req.method == "GET":
            return _json(200, daily_lists.view(hotel, kind))
        if what == "lists" and req.method == "POST":
            try:
                day = date.fromisoformat(req.params.get("day", ""))
            except ValueError:
                return _json(400, {"error": "day"})
            if req.params.get("action") == "delete":  # vuilbak in de monitor: de bewaarde lijst van die dag wissen
                daily_lists.delete(hotel, kind, day)
                return _json(200, {"ok": True})
            if req.params.get("action") == "send":  # knop Versturen: de bewaarde lijst manueel versturen, met bericht
                try:
                    note = str((req.get_json() or {}).get("note") or "")
                except ValueError:
                    note = ""
                channel = req.params.get("channel", "")  # leeg = alles, email, whatsapp of sms = alleen dat kanaal
                if channel not in ("", "email", "whatsapp", "sms"):
                    return _json(400, {"error": "channel"})
                return _json(200, daily_lists.send_saved(hotel, kind, day, by=_admin_user(req) or "", note=note,
                                                         channel=channel))
            # Eerst leest de robot de reservaties van die dag in Lighthouse; daarna maakt de timer de lijst
            channel = req.params.get("channel", "")  # Maken en versturen: leeg = alles, of alleen email, whatsapp, sms
            if channel not in ("", "email", "whatsapp", "sms"):
                return _json(400, {"error": "channel"})
            result = daily_lists.request(hotel, kind, day, by=_admin_user(req) or "", send_now=req.params.get("send") == "1",
                                         channel=channel)
            return _json(200, {"ok": True} | result)
        return _json(405, {"error": "method"})
    if req.method == "GET" and what == "guests":
        return _json(200, admin.list_request(hotel, what, req.params))
    if req.method == "POST" and what == "maintenance":
        # Knop "Synchroniseren": gasten koppelen, voorbije verblijven meetellen, opruimen
        from hotel_checkin.processes import maintenance

        return _json(200, maintenance.run(hotel))
    if req.method == "POST" and what == "guests":
        # Mogelijke dubbels: samenvoegen of onthouden dat het andere personen zijn
        a, b = req.params.get("a", ""), req.params.get("b", "")
        if req.params.get("action") == "merge":
            return _json(200, {"ok": admin.merge_guests(hotel, a, b)})
        if req.params.get("action") == "different":
            return _json(200, {"ok": admin.mark_guests_different(hotel, a, b, req.params.get("value", ""))})
        if req.params.get("action") == "shared":
            # nummer of adres van een boekingssite of bureau: ?action=shared&value=+61730836162
            return _json(200, {"ok": admin.mark_shared_contact(hotel, req.params.get("value", ""))})
        if req.params.get("action") == "pref":
            # vinkje Verblijf bij één adres: ?action=pref&a=<guest_id>&channel=email&address=<adres>&on=1
            p = req.params
            return _json(200, {"ok": admin.set_contact_pref(hotel, a, p.get("channel", ""), p.get("address", ""),
                                                            p.get("on", "") == "1")})
        if req.params.get("action") == "invoice":
            # betaalt op factuur achteraf: ?action=invoice&a=<guest_id>&on=1 (aan) of on=0
            return _json(200, admin.set_invoice_later(hotel, a, req.params.get("on", "") == "1"))
        if req.params.get("action") == "marketing":
            # marketing voor één adres: ?action=marketing&email=<adres>&on=1 (aan) of on=0 (uit)
            return _json(200, admin.set_marketing(hotel, req.params.get("email", ""), req.params.get("on", "") == "1"))
        if req.params.get("action") == "detach":
            # reservatie bij de verkeerde gast: ?action=detach&reservation=<id>
            return _json(200, admin.detach_reservation(hotel, req.params.get("reservation", "")))
        if req.params.get("action") == "channels":
            # kanalen voor één gast uitzetten: ?action=channels&a=<guest_id>&muted=email,sms
            muted = [c for c in req.params.get("muted", "").split(",") if c]
            return _json(200, {"ok": admin.set_muted_channels(hotel, a, muted)})
        return _json(400, {"error": "action"})
    if req.method == "POST" and what == "select":
        # Berichten op selectie: ?id=<reservatie>&on=1 (aanvinken) of on=0
        p = req.params
        return _json(200, admin.select_for_messages(hotel, p.get("id", ""), p.get("on", "") == "1"))
    if req.method == "POST" and what == "contact":
        # Met de hand een e-mailadres of gsm-nummer toevoegen: ?id=<reservatie>&email=..&phone=..
        p = req.params
        return _json(200, admin.add_contact(hotel, p.get("id", ""), p.get("email", ""), p.get("phone", "")))
    if req.method == "POST" and what in ("contact_edit", "billing"):
        # Zijpaneel: contactgegevens of facturatiegegevens aanpassen (alleen bij ons): ?id=<reservatie>, JSON-body
        try:
            body = req.get_json() or {}
        except ValueError:
            return _json(400, {"error": "body"})
        if what == "billing":
            return _json(200, admin.edit_billing(hotel, req.params.get("id", ""), body))
        return _json(200, admin.edit_contact(hotel, req.params.get("id", ""), body, _admin_user(req) or ""))
    if req.method == "POST" and what == "dismiss":
        # Mislukte berichten van een reservatie negeren op Vandaag: ?id=<reservatie>
        return _json(200, admin.dismiss_failed(hotel, req.params.get("id", ""), _admin_user(req) or ""))
    if req.method == "POST" and what == "resend":
        # Eén bericht nu (opnieuw) versturen: ?id=<reservatie>&step=<stap>&channel=<kanaal>&to=<adres>
        p = req.params
        return _json(200, admin.resend(hotel, p.get("id", ""), p.get("step", ""), p.get("channel", ""),
                                       p.get("to", ""), _admin_user(req) or ""))
    if req.method == "GET" and what == "runs":
        data = admin.runs(hotel)
        if cloud_robot.available():
            data["executions"] = cloud_robot.executions()
            data["running"] = cloud_robot.running(data["executions"])
        return _json(200, data | {"can_run": cloud_robot.available(), "cloud": True})
    if req.method == "POST" and what == "run":
        # De robot (browser) draait als Container Apps Job, niet in de Function App
        if not cloud_robot.available():
            return _json(501, {"error": "robot_not_in_cloud"})
        started = cloud_robot.start()
        if started:  # meteen een live regel in het robotlog, nog voor Azure de robot echt start
            from hotel_checkin.core import progress

            for h in list_hotels():
                progress.step(h, "robot", "gevraagd in de monitor: Azure start de robot (duurt meestal 40 tot 60 s)",
                              force=True)
        return _json(200, {"started": started})
    if req.method == "DELETE" and what == "runs":
        # Eén regel uit het robotlogboek verwijderen (vuilbakje in de monitor)
        if req.params.get("all") == "1":
            return _json(200, {"deleted": admin.delete_runs(hotel, req.params.get("task"))})
        return _json(200, {"deleted": admin.delete_run(hotel, req.params.get("id", ""))})
    return _json(404, {"error": "not_found"})


@app.timer_trigger(schedule="0 * * * * *", arg_name="timer", run_on_startup=False, use_monitor=False)
def mail_trigger(timer: func.TimerRequest) -> None:
    """Elke minuut: meldingen van Lighthouse/Cubilis in de mailbox starten de robot (processes/mail_trigger.py), de
    robot als vangnet starten volgens [robot] check_minutes (processes/robot_schedule.py), en de ontbijtlijst en
    kuislijst maken zodra de robot nalas (processes/daily_lists.py). Samen in één timer: geen extra uitvoeringen
    (kost). De robot heeft geen eigen schema in Azure meer."""
    import logging

    from hotel_checkin.processes import daily_lists, robot_schedule
    from hotel_checkin.processes import mail_trigger as process

    for hotel_id in list_hotels():
        try:
            # 's nachts niet: de meldingen blijven in de mailbox en starten de robot aan het einde van de nacht
            if process.enabled(hotel_id) and not robot_schedule.is_night(hotel_id):
                process.run(hotel_id)
                process.cleanup(hotel_id)  # eenmalig: oude verwerkte mails naar hun map
        except Exception:
            logging.exception("%s: mail_trigger mislukt", hotel_id)
        try:  # index van de lijsten in de monitor (eenmalig opbouwen, daarna alleen een leesactie)
            from hotel_checkin.guests import index as list_index

            list_index.ensure(hotel_id)
        except Exception:
            logging.exception("%s: index van de lijsten opbouwen mislukt", hotel_id)
        try:  # eenmalig: bestaande dubbele gastprofielen samenvoegen (daarna alleen nog één leesactie)
            from hotel_checkin.processes import maintenance

            maintenance.merge_once(hotel_id)
        except Exception:
            logging.exception("%s: dubbele gastprofielen samenvoegen mislukt", hotel_id)
        try:  # eerst de lijsten: een gevraagde lijst op een vast uur gebruikt de robotrun van dat uur
            daily_lists.run(hotel_id)
        except Exception:
            logging.exception("%s: dagelijkse lijsten mislukt", hotel_id)
        try:
            robot_schedule.run(hotel_id)
        except Exception:
            logging.exception("%s: robot op schema starten mislukt", hotel_id)
        try:  # Nieuwe versie met een herstelling voor Lighthouse? Dan meteen de zelftest (PRD: alleen als geblokkeerd)
            from hotel_checkin.processes import repair

            repair.ensure_selftest(hotel_id)
        except Exception:
            logging.exception("%s: zelftest na herstelling niet gevraagd", hotel_id)



@app.timer_trigger(schedule="0 */2 * * * *", arg_name="timer", run_on_startup=False, use_monitor=False)
def send_messages(timer: func.TimerRequest) -> None:
    """Elke 2 minuten: berichten uit de workflow versturen die nu moeten (processes/send_messages.py)."""
    import logging

    from hotel_checkin.processes import send_messages as process

    from hotel_checkin.processes import demo

    for hotel_id in list_hotels():
        try:
            process.run(hotel_id)
        except Exception:
            logging.exception("%s: berichten versturen mislukt", hotel_id)
        if demo.available():  # testreservaties van de testpagina (alleen buiten PRD): geplande stappen uitvoeren
            try:
                demo.run_due(hotel_id)
            except Exception:
                logging.exception("%s: testreservaties opvolgen mislukt", hotel_id)


@app.timer_trigger(schedule="0 */15 * * * *", arg_name="timer", run_on_startup=False, use_monitor=False)
def oversight(timer: func.TimerRequest) -> None:
    """Elke 15 minuten: dagelijks overzicht van de aankomsten en waarschuwingen (processes/oversight.py).
    Los van de robot, zodat een robot die stilvalt toch gemeld wordt."""
    import logging

    from hotel_checkin.processes import oversight as process
    from hotel_checkin.processes import whatsapp_templates

    for hotel_id in list_hotels():
        try:
            process.run(hotel_id)
        except Exception:
            logging.exception("%s: bewaking mislukt", hotel_id)
        try:  # WhatsApp-sjablonen die nog wachten op Meta: status vragen (goedgekeurd = actief). Anders niets.
            for change in whatsapp_templates.check(hotel_id):
                logging.info("%s: WhatsApp-sjabloon %s", hotel_id, change)
        except Exception:
            logging.exception("%s: status van de WhatsApp-sjablonen niet opgevraagd", hotel_id)
