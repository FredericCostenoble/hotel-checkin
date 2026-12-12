"""Verkenning van de Lighthouse Channel Manager (vroeger Cubilis), alleen lezen, om er een bouwblok voor te bouwen.

    python -m hotel_checkin.pms.explore_channel_manager lucca
    python -m hotel_checkin.pms.explore_channel_manager lucca https://.../pad   # extra pagina

Meldt aan met dezelfde robotgebruiker als de Reservation Manager (LighthouseSession, met MFA-code),
zoekt de weg naar de Channel Manager en beschrijft de pagina's over reservaties.
Klikt niets aan behalve gewone links (navigeren), vult niets in en wijzigt niets.

Schrijft naar lighthouse-explore/channel-manager/ (niet in git):
- structuur.md (in de robotcontainer ook in de opslag, tabel PmsEvidence, deel channel-manager-explore): opbouw van de pagina's ZONDER gastgegevens (koppen, kolomtitels, velden, linkpatronen
  met id's vervangen) en de achtergrondverzoeken (adres en sleutels van JSON-antwoorden, geen waarden).
  Dit bestand mag gedeeld worden.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from hotel_checkin.pms.explore import _JS, _md
from hotel_checkin.pms.lighthouse_browser import LighthouseSession

OUT = Path("lighthouse-explore/channel-manager")

# Mogelijke ingangen: eerst wat de Reservation Manager zelf aanbiedt (links met channel/cubilis), dan deze.
CANDIDATES = [
    "https://channelmanager.mylighthouse.com/",
]
# Gekende pagina's van de Channel Manager (verkenning 12/12/2026), rechtstreeks openen (alleen lezen).
# Niet: /OldSkin/ManualReservation (nieuwe reservering), /Customer/Conditions (voorwaarden aanvaarden).
CM_BASE = "https://channelmanager.mylighthouse.com"
CM_PAGES = [
    "/Customer/Dashboard",
    "/Customer/Reservations",
    "/Customer/Calendar",
    "/Customer/Accommodations",
    "/Customer/RatePlans",
    "/Customer/Seasons",
    "/Customer/Integrations",
    "/Customer/Settings/ChannelManager",
]
# Links in de Channel Manager die we volgen (tekst of pad): alles rond reservaties
FOLLOW = re.compile(r"reserv|booking|boeking|arriv|aankomst", re.IGNORECASE)
NEVER = re.compile(r"logout|afmeld|delete|verwijder|cancel|annul|confirm|bevestig|new|nieuw|create|edit|save", re.IGNORECASE)
MAX_FOLLOW = 10


def _pattern(url: str) -> str:
    u = urlparse(url)
    path = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27,}", "{uuid}", u.path, flags=re.IGNORECASE)
    path = re.sub(r"\d{2,}", "{n}", path)
    if "channelmanager." in u.netloc and u.path.startswith("/api/"):  # parameters van de API tonen (geen vrije tekst)
        query = re.sub(r"(^|&)(query|searchQuery)=[^&]*", r"\1\2=", u.query)
    else:
        query = re.sub(r"=[^&]*", "=", u.query)
    return f"{u.scheme}://{u.netloc}{path}" + (f"?{query}" if query else "")


def _json_shape(value, depth: int = 0):
    """Vorm van een JSON-antwoord: sleutels en types, geen waarden."""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {k: _json_shape(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        return [_json_shape(value[0], depth + 1)] if value else []
    return type(value).__name__


class _Recorder:
    """Houdt de achtergrondverzoeken (XHR/fetch) bij: methode, adrespatroon, status, vorm van het JSON-antwoord."""

    def __init__(self):
        self.seen: dict[str, dict] = {}

    def __call__(self, response) -> None:
        req = response.request
        if req.resource_type not in ("xhr", "fetch"):
            return
        key = f"{req.method} {_pattern(response.url)}"
        if key in self.seen:
            return
        entry = {"status": response.status, "type": response.headers.get("content-type", "")}
        if "json" in entry["type"]:
            try:
                entry["shape"] = _json_shape(response.json())
            except Exception:  # noqa: BLE001 - leeg of geen geldige JSON
                pass
        self.seen[key] = entry

    def md(self) -> str:
        lines = ["## Achtergrondverzoeken (XHR/fetch)", ""]
        for key, e in sorted(self.seen.items()):
            lines.append(f"- {key} -> {e['status']} {e['type'].split(';')[0]}")
            if "shape" in e:
                lines.append("  vorm: " + json.dumps(e["shape"], ensure_ascii=False)[:1500])
        return "\n".join(lines) + "\n\n"


# Opbouw van het hoofdgedeelte (tabel of lijst) met alle inhoud gemaskeerd: letters worden x, cijfers 9.
# Alleen kolomtitels, labels en knoppen blijven leesbaar. Zo zien we klassen, structuur en datumformaat, geen gastgegevens.
_SKELETON_JS = r"""() => {
  const root = document.querySelector('#content, main, [role=main], .main-content, .content')
             || document.querySelector('.main-container') || document.body;
  const c = root.cloneNode(true);
  c.querySelectorAll('script, style, svg, img, noscript').forEach(e => e.remove());
  c.querySelectorAll('tbody').forEach(tb => [...tb.children].slice(3).forEach(r => r.remove()));
  const walk = (n, k) => {
    if (n.nodeType === 3) { if (!k && n.textContent.trim()) n.textContent = n.textContent.replace(/\p{L}/gu, 'x').replace(/\d/g, '9'); return; }
    if (n.nodeType !== 1) return;
    for (const a of [...n.attributes]) {
      if (/^(class|id|role|type|name|for|data-[\w-]*field[\w-]*|aria-label)$/.test(a.name)) continue;
      if (a.name === 'href') { n.setAttribute('href', a.value.replace(/[0-9a-f]{8}-[0-9a-f-]{27,}/gi, '{uuid}').replace(/\d{2,}/g, '{n}').replace(/=[^&]*/g, '=')); continue; }
      n.setAttribute(a.name, a.value.replace(/\p{L}/gu, 'x').replace(/\d/g, '9').slice(0, 40));
    }
    if (n.tagName === 'INPUT' || n.tagName === 'TEXTAREA') n.setAttribute('value', '');
    const kk = k || /^(TH|THEAD|LABEL|BUTTON|LEGEND|H1|H2|H3|H4|NAV)$/.test(n.tagName);
    n.childNodes.forEach(ch => walk(ch, kk));
  };
  walk(c, false);
  return c.outerHTML.replace(/\s+/g, ' ').slice(0, 12000);
}"""


# Instellingen > Distributie in de Reservation Manager: koppeling van kamertypes, tarieven en extra's met de Channel
# Manager. Alleen instellingen van het hotel (geen gastgegevens): tabellen tblConnections onverkort (eerste rijen).
_CONNECTIONS_JS = r"""() => [...document.querySelectorAll('table.tblConnections')].map(t => {
  const c = t.cloneNode(true);
  const rows = c.querySelectorAll('tbody > tr, :scope > tr');
  [...rows].slice(8).forEach(r => r.remove());
  const box = t.closest('.panel, .card, .jarviswidget, section, .col-md-6, .col-lg-6') || t.parentElement;
  const title = [...box.querySelectorAll('h1,h2,h3,h4,h5,legend,strong')].map(e => e.innerText.trim()).filter(Boolean).slice(0, 3).join(' / ');
  return { cls: t.className, rows: t.querySelectorAll('tr').length, title,
           html: c.outerHTML.replace(/\s+/g, ' ').slice(0, 6000) };
})"""


def _connections(page) -> str:
    try:
        tables = page.evaluate(_CONNECTIONS_JS)
    except Exception as exc:  # noqa: BLE001
        return f"Koppeltabellen niet gelezen ({type(exc).__name__})\n\n"
    out = ["### Koppeltabellen (instellingen, eerste 8 rijen)", ""]
    for t in tables:
        out += [f"- {t['cls']} ({t['rows']} rijen) titel={t['title']!r}", t["html"], ""]
    return "\n".join(out) + "\n"


def _skeleton(page) -> str:
    try:
        return "Opbouw (gemaskeerd):\n" + page.evaluate(_SKELETON_JS) + "\n\n"
    except Exception as exc:  # noqa: BLE001
        return f"Opbouw niet gelezen ({type(exc).__name__})\n\n"


KEEP = {"status", "state", "channelName", "confirmed", "creationDate", "arrivalDate", "departureDate", "nights",
        "occupancy", "name", "id", "rateId", "date"}  # geen gastgegevens: status, kanaal, datums, namen van kamertypes


def _masked(value, depth: int = 0, keep: frozenset | set = frozenset()):
    """Voorbeeld van een JSON-waarde met alle tekst gemaskeerd (letters x, cijfers 9): toont formaten (datums,
    bedragen, codes), geen inhoud. Getallen worden 9, booleans en null blijven. Lijsten: alleen het eerste element."""
    if depth > 5:
        return "..."
    if isinstance(value, dict):
        return {k: (v if k in keep and not isinstance(v, (dict, list)) else _masked(v, depth + 1, keep))
                for k, v in list(value.items())[:60]}
    if isinstance(value, list):
        if keep and value and isinstance(value[0], dict) and "guestName" in value[0]:  # reservaties: alle rijen tonen
            return [_masked(v, depth + 1, keep) for v in value[:25]]
        return [_masked(value[0], depth + 1, keep), f"... {len(value)} stuks"] if value else []
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return 9
    return re.sub(r"\d", "9", re.sub(r"[^\W\d_]", "x", str(value)))[:40]


def _api(page, path: str, report: list[str]):
    """GET op de API van de Channel Manager; schrijft adres, status en vorm (sleutels en types) in het verslag.
    Geeft (sleutel, waarde) terug van een reservatie-id als het antwoord een lijst reservaties bevat."""
    try:
        resp = page.request.get(CM_BASE + path, headers={"Accept": "application/json"})
        body = resp.json() if "json" in resp.headers.get("content-type", "") else None
    except Exception as exc:  # noqa: BLE001
        report.append(f"- GET {_pattern(CM_BASE + path)}: fout {type(exc).__name__}")
        return None
    report.append(f"- GET {_pattern(CM_BASE + path)} -> {resp.status} {resp.headers.get('content-type', '').split(';')[0]}")
    if body is not None:
        report.append("  voorbeeld (gemaskeerd): " + json.dumps(_masked(body, keep=KEEP if "Reservations/search" in path else set()),
                                                                   ensure_ascii=False)[:8000])
    if "Reservations/search" in path and body is not None:
        items = body if isinstance(body, list) else next((v for v in body.values() if isinstance(v, list)), []) \
            if isinstance(body, dict) else []
        if items and isinstance(items[0], dict):
            for key in ("id", "reservationId", "ReservationId", "Id", "cmId", "channelManagerId"):
                if key in items[0]:
                    return key, str(items[0][key])
    return None


def _api_ids(page, path: str) -> list[str]:
    """Nummers van groepen (kamertypes) uit een antwoord van de beschikbaarheid, om verder op te vragen."""
    try:
        body = page.request.get(CM_BASE + path, headers={"Accept": "application/json"}).json()
    except Exception:  # noqa: BLE001
        return []
    found: list[str] = []

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k.lower() in ("groupid", "accommodationgroupid", "accommodationtypeid", "id") and isinstance(x, int):
                    found.append(str(x))
                walk(x)
        elif isinstance(v, list):
            for x in v[:10]:
                walk(x)

    walk(body)
    return list(dict.fromkeys(found))


def _calendar_code(page) -> list[str]:
    """Scripts van /Customer/Calendar ophalen en de plaatsen tonen waar de code de API aanspreekt (vooral om te
    bewaren: post/put/patch). Code van Lighthouse, geen gastgegevens."""
    out = ["## Code van de Kalender: API-oproepen", ""]
    try:
        page.goto(CM_BASE + "/Customer/Calendar")
        _settle(page)
        srcs = page.evaluate("() => [...document.scripts].map(s => s.src).filter(Boolean)")
    except Exception as exc:  # noqa: BLE001
        return [*out, f"pagina niet geopend ({type(exc).__name__})", ""]
    out.append("Scripts: " + ", ".join(_pattern(x) for x in srcs))
    seen: set[str] = set()
    for src in srcs:
        if "channelmanager." not in src:
            continue
        try:
            code = page.request.get(src).text()
        except Exception:  # noqa: BLE001
            continue
        hits = [m.start() for m in re.finditer(r"api/(Availability|Rates?|Restriction|Calendar|Closeout|Sync|Price)",
                                                code, re.IGNORECASE)]
        out.append(f"- {_pattern(src)}: {len(code)} tekens, {len(hits)} plaatsen")
        for pos in hits:
            snippet = code[max(0, pos - 300):pos + 400].replace("\n", " ")
            key = re.sub(r"\s+", " ", code[pos:pos + 60])
            if key in seen:
                continue
            seen.add(key)
            out.append("  ..." + re.sub(r"\s+", " ", snippet) + "...")
            if len(seen) > 60:
                break
        # Bewaren: post/put/patch naar /api/availability... (ook via method:"post",url:...) en relatieve oproepen op
        # een client met baseURL (bv. "/api/Availability"): ruime uitsnede vanaf de oproep
        saves = list(re.finditer(r'(?:\.(?:post|put|patch)\(\s*|method:\s*"(?:post|put|patch)"\s*,\s*url:\s*)'
                                 r'"(/api/[Aa]vailability[^"]*|/(?!api)[A-Za-z][^"]{0,60})"', code))
        # Ook oproepen met een sjabloon (`...${x}`) of variabele, als er in de buurt over beschikbaarheid/prijs/minStay
        # gesproken wordt: de cel bewerken in de Kalender
        extra = [m for m in re.finditer(r"\.(?:post|put|patch)\(\s*[`'\"\w]", code)
                 if re.search(r"minStay|isClosed|canCheckin|singleUsePrice|isAvailabilityManuallyChanged",
                              code[max(0, m.start() - 2500):m.start() + 1500])]
        out.append(f"  oproepen bij beschikbaarheid/prijs: {len(extra)}")
        for m in extra[:30]:
            out.append("  ### ..." + re.sub(r"\s+", " ", code[max(0, m.start() - 1200):m.start() + 900]) + "...")
        saves.sort(key=lambda m: "vailab" not in code[max(0, m.start() - 400):m.start() + 400].lower())
        out.append(f"  bewaar-oproepen: {len(saves)}")
        for m in saves[:25]:
            out.append(f"  >>> {m.group(1)}: ..." + re.sub(r"\s+", " ", code[max(0, m.start() - 800):m.start() + 1500])
                       + "...")
    return [*out, ""]


def _library_selftest(lh: LighthouseSession) -> list[str]:
    """De functies van pms/channel_manager.py op het echte systeem: aantallen, statussen, vormen. Geen namen."""
    from datetime import date, datetime, timedelta

    from hotel_checkin.pms import channel_manager as cmlib
    from hotel_checkin.pms.channel_manager_browser import ChannelManagerSession
    from hotel_checkin.pms.channel_manager_parse import TZ

    cm = ChannelManagerSession.__new__(ChannelManagerSession)
    cm.hotel_id, cm.base, cm.lh = lh.hotel_id, CM_BASE, lh
    hotel = lh.hotel_id
    start = date.today()
    end = start + timedelta(days=6)
    out: list[str] = []

    def step(name, fn):
        try:
            out.append(f"- {name}: {fn()}")
        except Exception as exc:  # noqa: BLE001
            out.append(f"- {name}: FOUT {type(exc).__name__}: {str(exc)[:200]}")

    def distribution():
        d = cmlib.get_distribution(hotel, cm)
        linked = sum(1 for r in d.rm_rates if r.connected)
        return f"{len(d.room_types)} kamertypes CM, {len(d.rm_rates)} tarieven RM, {linked} gekoppeld"

    rows: list = []

    def reservations():
        rows.extend(cmlib.get_reservations(hotel, datetime.now(TZ) - timedelta(days=7), cm))
        statuses = sorted({r.status for r in rows})
        channels = sorted({r.channel or "-" for r in rows})
        return f"{len(rows)} stuks, statussen {statuses}, kanalen {channels}"

    def detail():
        r = cmlib.get_reservation(hotel, rows[0].number, cm)
        rooms = "; ".join(f"type {x.room_type_id or '?'} tarief {'ja' if x.rate_plan else 'nee'} {x.adults}+"
                          f"{x.children} {len(x.price_per_night)} nachten totaal {x.total}" for x in r.rooms)
        return (f"status {r.status}, {r.arrival} > {r.departure}, totaal {r.total} {r.currency}, kamers: {rooms}, "
                f"virtuele kaart {r.virtual_card}, e-mail {'ja' if r.guest.email else 'nee'}, "
                f"nummer kanaal {'ja' if r.channel_reference else 'nee'}")

    chans: list = []

    def channels():
        chans.extend(cmlib.get_channels(hotel, cm))
        return ", ".join(f"{c.id} {c.name} ({'aan' if c.enabled else 'uit'})" for c in chans)

    def calendar(channel_id=None):
        days = cmlib.get_calendar(hotel, start, end, cm, channel_id)
        return f"{len(days)} regels, voorbeeld {days[0] if days else '-'}"

    step("distributie", distribution)
    step("reservaties 7 dagen", reservations)
    if rows:
        step("detail eerste reservatie", detail)
    step("kanalen", channels)
    step("kalender alle kanalen 7 dagen", calendar)
    for c in [c for c in chans if c.enabled][:2]:
        step(f"kalender kanaal {c.id} 7 dagen", lambda c=c: calendar(c.id))
    return [*out, ""]


def _describe(page) -> str:
    try:
        info = page.evaluate(_JS)
    except Exception as exc:  # noqa: BLE001
        return f"## {_pattern(page.url)}\n(niet gelezen: {type(exc).__name__})\n\n"
    info["url"] = _pattern(page.url)
    if "{n}" in info["url"] or "{uuid}" in info["url"]:
        info["headings"] = []  # pagina van één reservatie: koppen kunnen de gastnaam bevatten
    return _md(info)


def _nav_links(page, menu_only: bool = True) -> list[tuple[str, str]]:
    """Links op de pagina als (tekst, volledig adres). menu_only: alleen links in menu's, kop of zijbalk (daar staan
    geen gastnamen); anders alle links buiten tabellen (tekst dan niet tonen, alleen gebruiken om te kiezen)."""
    return page.evaluate(r"""menuOnly => [...document.querySelectorAll('a[href]')]
      .filter(a => !a.closest('td'))
      .filter(a => !menuOnly || a.closest('nav, header, aside, [role=navigation], [role=menu], .navbar, .sidebar, .menu'))
      .map(a => [(a.innerText || a.title || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 40),
                 new URL(a.getAttribute('href'), location.href).href])""", menu_only)


def _settle(page) -> None:
    page.wait_for_load_state("load")
    try:
        page.wait_for_load_state("networkidle", timeout=8_000)
    except Exception:  # noqa: BLE001 - verkenning: dan verder met wat er is
        pass


def explore(lh: LighthouseSession, extra: list[str], report: list[str]) -> str:
    """Vult report aan terwijl het loopt: bij een fout blijft wat al gevonden werd bewaard."""
    page = lh.page
    rec = _Recorder()
    page.on("response", rec)
    report += ["# Lighthouse Channel Manager: verkenning (alleen gelezen, geen gastgegevens)", ""]

    # 1. Wat biedt de Reservation Manager aan als link naar de Channel Manager?
    lh.goto("/Customer/Dashboard")
    _settle(page)
    rm_links = [(t, h) for t, h in _nav_links(page, menu_only=False) if re.search(r"channel|cubilis|kanaal", t + h, re.IGNORECASE)]
    report += ["## Links in de Reservation Manager naar channel/cubilis", ""]
    report += [f"- {t!r}: {_pattern(h)}" for t, h in dict.fromkeys(rm_links)] or ["- geen"]
    report.append("")

    # 2. Ingangen proberen: waar komen we terecht (met de aangemelde Lighthouse-sessie)?
    entries = [h for _, h in rm_links] + CANDIDATES + extra
    reached: list[str] = []
    report += ["## Ingangen", ""]
    for url in dict.fromkeys(entries):
        try:
            resp = page.goto(url)
            _settle(page)
            status = resp.status if resp else "?"
        except Exception as exc:  # noqa: BLE001
            report.append(f"- {_pattern(url)}: fout {type(exc).__name__}")
            continue
        login = page.locator("input[type=password]").count() > 0
        report.append(f"- {_pattern(url)} -> {_pattern(page.url)} ({status}){' AANMELDPAGINA' if login else ''}"
                      f" titel={page.title()[:60]!r}")
        if not login and status != "?" and int(status) < 400:
            reached.append(page.url)
            report.append(_describe(page))
            if "/Settings/Cubilis" in page.url:
                report.append(_connections(page))
            else:
                report.append(_skeleton(page))
            # Apps/hotels in het menu (bv. app.mylighthouse.com): tekst + patroon
            links = [(t, _pattern(h)) for t, h in _nav_links(page) if t]
            report.append("Menulinks: " + "; ".join(f"{t} = {h}" for t, h in dict.fromkeys(links))[:3000])
            report.append("")

    # 3. In wat bereikt werd: links rond reservaties volgen (alleen lezen)
    report += ["## Pagina's rond reservaties", ""]
    queue: list[str] = []
    for start in reached:
        if "reservationmanager" in start:
            continue
        try:
            page.goto(start)
            _settle(page)
            links = _nav_links(page, menu_only=False)
        except Exception as exc:  # noqa: BLE001 - verkenning: volgende ingang
            report.append(f"- {_pattern(start)}: links niet gelezen ({type(exc).__name__})")
            continue
        for text, href in links:
            same_site = urlparse(href).netloc.endswith("mylighthouse.com") or "cubilis" in href
            if (same_site and FOLLOW.search(text + " " + urlparse(href).path) and not NEVER.search(text + href)
                    and "reservationmanager" not in href):
                queue.append(href)
    for href in [CM_BASE + p for p in CM_PAGES] + list(dict.fromkeys(queue))[:MAX_FOLLOW]:
        try:
            page.goto(href)
            _settle(page)
            if "/Conditions" in page.url:  # de robotgebruiker moet eerst de voorwaarden aanvaarden: niet doen
                report.append(f"## {_pattern(href)}\nDOORGESTUURD naar {_pattern(page.url)} (voorwaarden niet aanvaard)\n")
                continue
            report.append(_describe(page))
            report.append(_skeleton(page))
        except Exception as exc:  # noqa: BLE001
            report.append(f"## {_pattern(href)}\n(fout {type(exc).__name__})\n")

    # 4. Eén reservatie openen vanuit de lijst (detailpagina, gemaskeerd; koppen weggelaten)
    try:
        page.goto(CM_BASE + "/Customer/Reservations")
        _settle(page)
        hrefs = page.evaluate(r"""() => [...document.querySelectorAll('table a[href], [class*=reserv] a[href]')]
            .map(a => new URL(a.getAttribute('href'), location.href).href)
            .filter(h => /reserv|booking/i.test(h) && !/new|create|manual|cancel|confirm|delete/i.test(h))""")
        report += ["## Detail van een reservatie", f"Linkpatronen in de lijst: {sorted({_pattern(h) for h in hrefs})[:15]}", ""]
        if hrefs:
            page.goto(hrefs[0])
            _settle(page)
            info = page.evaluate(_JS)
            info["url"] = _pattern(page.url)
            info["headings"] = []
            report.append(_md(info))
            report.append(_skeleton(page))
    except Exception as exc:  # noqa: BLE001
        report.append(f"Detail niet gelezen ({type(exc).__name__}: {str(exc)[:200]})")

    # 5. De API van de Channel Manager rechtstreeks (alleen GET): vorm van de antwoorden, geen waarden
    report += ["## API van de Channel Manager (vorm van de antwoorden)", ""]
    from datetime import date, timedelta

    start = date.today()
    end = start + timedelta(days=13)
    paths = [
        "/api/Reservations/search?query=&viewState=0&reservationStateFilter=0&take=25&pageIndex=0",
        "/api/Reservations/search?query=&viewState=0&reservationStateFilter=2&take=5&pageIndex=0",
        "/api/Reservations/search?query=&viewState=0&reservationStateFilter=0&take=5&pageIndex=1",
        f"/api/Availability/master/{start}/{end}",
        "/api/Accommodations/checkboxes?languageId=1",
        "/api/Channels/checkboxes",
        "/api/PmsOverview/pmsConnections?includeInactive=false",
        "/api/Payment/propertyVccSupport",
        f"/api/seasons/date/{start}/{end}",
        "/api/RatePlans",
        "/api/Accommodations",
    ]
    rid = None
    for path in paths:
        rid = _api(page, path, report) or rid
    groups = _api_ids(page, f"/api/Availability/master/{start}/{end}")
    for g in groups[:2]:
        _api(page, f"/api/Availability/v2/{start}/{end}/group/{g}", report)
    for ch in (4, 5):
        _api(page, f"/api/Availability/v2/{start}/{end}/channel/{ch}", report)
    if rid:
        report.append(f"Eerste reservatie-id gevonden (sleutel {rid[0]!r}), detail proberen:")
        for path in (f"/api/Reservations/{rid[1]}", f"/api/Reservations/detail/{rid[1]}", f"/api/Reservation/{rid[1]}",
                     f"/api/Reservations/{rid[1]}/details"):
            _api(page, path, report)
        try:
            page.goto(f"{CM_BASE}/Customer/Reservations/Print/{rid[1]}")
            _settle(page)
            labels = page.evaluate(r"""() => [...document.querySelectorAll('#content b, #content strong, #content .onderdeeltitle')]
                .map(e => e.innerText.trim()).filter(t => t && !/\d/.test(t) && t.length < 40)""")
            report.append("Labels op de printpagina (vetgedrukt en titels, zonder cijfers): " + " | ".join(dict.fromkeys(labels)))
            spans = page.evaluate(r"""() => [...document.querySelectorAll('#content td.extra span')].map(e => e.innerText.trim())""")
            # Woorden zonder cijfers en zonder hoofdletter-namen blijven leesbaar, rest gemaskeerd
            report.append("Regels kamerdetails (vaste woorden leesbaar): " + " | ".join(
                re.sub(r"\d", "9", " ".join(w if w.lower() in {"prijs", "voor", "price", "for", "rate", "naam", "name",
                                                                  "eur", "kamer", "room", "gast", "guest"} else
                                              re.sub(r"[^\W\d_]", "x", w) for w in t.split())) for t in spans[:12]))
        except Exception as exc:  # noqa: BLE001
            report.append(f"Print-pagina niet gelezen ({type(exc).__name__})")

    # 5b. Hoe de Kalender bewaart: de JavaScript-code van de pagina doorzoeken naar API-adressen en methodes
    # (alleen code downloaden en lezen, niets versturen)
    report += _calendar_code(page)

    # 6. De library zelf (pms/channel_manager.py) op het echte systeem: aantallen en vormen, geen namen
    report += ["## Zelftest library channel_manager (alleen lezen)", ""]
    report += _library_selftest(lh)

    report.append(rec.md())
    return "\n".join(report)


def main() -> None:
    p = argparse.ArgumentParser(description="Channel Manager verkennen (alleen lezen, geen gastgegevens)")
    p.add_argument("hotel_id")
    p.add_argument("urls", nargs="*", help="extra pagina's om te beschrijven (volledig adres)")
    p.add_argument("--show", action="store_true", help="zichtbare browser")
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    try:
        with LighthouseSession(args.hotel_id, headless=not args.show) as lh:
            explore(lh, args.urls, report)
    except Exception as exc:  # noqa: BLE001 - toch tonen wat al gevonden werd
        report.append(f"\nGESTOPT: {type(exc).__name__}: {str(exc)[:300]}")
    text = "\n".join(report)
    (OUT / "structuur.md").write_text(text, encoding="utf-8")
    if os.environ.get("STORAGE_TABLE_ENDPOINT"):  # in de robotcontainer: bewaren, de workflow haalt het op
        from hotel_checkin.guests import repository as guests

        key = guests.save_evidence(args.hotel_id, "channel-manager-explore", {"part": "channel-manager-explore",
                                   "why": "verkenning Channel Manager"}, text, keep=1000)
        print(f"Bewaard in de opslag: {key}", flush=True)
    # Genummerde regels: in de containerlog (Log Analytics) kan de volgorde anders binnenkomen
    for i, line in enumerate(text.splitlines(), 1):
        print(f"CM|{i:05d}|{line}", flush=True)
    print(f"Klaar: {OUT}/structuur.md (niets gewijzigd).")


if __name__ == "__main__":
    main()
