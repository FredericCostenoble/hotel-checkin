"""Verkenning van de Lighthouse Reservation Manager, alleen lezen, om er een eigen Reservation Manager naast te bouwen.

    python -m hotel_checkin.pms.explore_reservation_manager lucca
    python -m hotel_checkin.pms.explore_reservation_manager lucca https://.../pad   # extra pagina's

Meldt aan met de robotgebruiker (LighthouseSession, met MFA-code) en beschrijft:
1. het menu van de Reservation Manager (tekst en linkpatroon),
2. het planbord: knoppen, menu's, legende, labels, data-attributen van de blokken (namen, geen waarden),
   gemaskeerde opbouw en de achtergrondverzoeken,
3. de instellingspagina's (koppen, kolomtitels, velden),
4. de helpfunctie: waar ze naartoe leidt, en de tekst van de helpartikels over planbord, reservaties, folio,
   facturen, kamers, tarieven, labels, rapporten (algemene handleiding, geen gastgegevens).
Klikt niets aan behalve gewone links (navigeren), vult niets in en wijzigt niets.

Schrijft naar lighthouse-explore/reservation-manager/structuur.md (niet in git); in de robotcontainer ook in de
opslag (tabel PmsEvidence, deel reservation-manager-explore), waar de workflow het ophaalt.
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from hotel_checkin.pms.explore_channel_manager import (
    _describe,
    _nav_links,
    _pattern,
    _Recorder,
    _settle,
    _skeleton,
)
from hotel_checkin.pms.lighthouse_browser import LighthouseSession

OUT = Path("lighthouse-explore/reservation-manager")
PART = "reservation-manager-explore"

# Nooit openen (ook al is navigeren alleen lezen): afmelden, nieuwe reservering, verwijderen, ...
NEVER = re.compile(r"logout|afmeld|log ?off|delete|verwijder|remove|cancel|annul|/Customer/Reservations/?$|"
                   r"/create|/new\b|/add\b|nieuw", re.IGNORECASE)
# Pagina's met gastgegevens per reservatie: alleen het patroon tonen, niet beschrijven
GUEST_PAGES = re.compile(r"/Reservations/(Detail|ContactDetails|Edit)|/Guests?/\w*/[0-9a-f-]{8,}|/Folios?/\w+/",
                         re.IGNORECASE)
HELP = re.compile(r"help|hulp|support|aide|hilfe|faq|kennisbank|knowledge|handleiding|manual|zendesk|intercom|"
                  r"freshdesk|helpcenter|helpscout|document", re.IGNORECASE)
# Helpartikels die we volledig lezen
TOPICS = re.compile(r"plan ?bo(a)?rd|planning|reserv|boeking|booking|folio|factu|invoice|rekening|betal|payment|"
                    r"kamer|room|accommod|tarie|rate|prijs|price|label|rapport|report|statist|check.?in|check.?out|"
                    r"housekeeping|schoonma|gast|guest|groep|group|allot|optie|option|toerist|city ?tax|kassa|pos|"
                    r"product|extra|dashboard|channel|kanaal|blokk|block|out of order|buiten dienst",
                    re.IGNORECASE)
HELP_CANDIDATES = [
    "https://help.mylighthouse.com/",
    "https://support.mylighthouse.com/",
    "https://helpcenter.mylighthouse.com/",
]
MAX_SETTINGS = 30
MAX_HELP_PAGES = 120
MAX_ARTICLE_CHARS = 6000

# Planbord: wat er te zien en te kiezen is, zonder gastgegevens. Teksten alleen uit knoppen, menu's, legende,
# kolomkoppen en labels; de blokken van reservaties alleen als klassen en namen van data-attributen.
_PLANBOARD_JS = r"""() => {
  const short = el => (el.innerText || el.textContent || el.title || el.getAttribute('aria-label') || '')
      .trim().replace(/\s+/g, ' ');
  const inBlock = el => el.closest('.planned-accommodation, [data-reservation], td[data-date]');
  const uniq = a => [...new Set(a.filter(Boolean))];
  const buttons = uniq([...document.querySelectorAll('button, a.btn, .btn, [role=button], input[type=button], input[type=submit]')]
      .filter(e => !inBlock(e)).map(e => short(e) || e.getAttribute('title') || '').filter(t => t.length < 50));
  const menus = uniq([...document.querySelectorAll('.dropdown-menu li, .context-menu li, [class*=contextmenu] li, [class*=context-menu] li, [role=menuitem], ul.menu li, .popover li')]
      .map(e => short(e)).filter(t => t && t.length < 60));
  const legend = uniq([...document.querySelectorAll('[class*=legend] *, [class*=legende] *')]
      .map(e => short(e)).filter(t => t && t.length < 50));
  const labels = uniq([...document.querySelectorAll('[data-labelname]')].map(e =>
      e.getAttribute('data-labelname').trim() + (e.getAttribute('data-labelcolor') || e.style.backgroundColor ? ' (' + (e.getAttribute('data-labelcolor') || e.style.backgroundColor) + ')' : '')));
  const blocks = [...document.querySelectorAll('.planned-accommodation, [data-reservation]')];
  const blockClasses = uniq(blocks.flatMap(b => [...b.classList]));
  const blockAttrs = uniq(blocks.flatMap(b => [...b.attributes].map(a => a.name)));
  const cellAttrs = uniq([...document.querySelectorAll('td[data-date]')].slice(0, 200).flatMap(c => [...c.attributes].map(a => a.name)));
  const cellClasses = uniq([...document.querySelectorAll('td[data-date]')].slice(0, 400).flatMap(c => [...c.classList]));
  const unitRows = [...document.querySelectorAll('tr.unit')];
  const unitAttrs = uniq(unitRows.flatMap(r => [...r.attributes].map(a => a.name)));
  const roomNames = uniq([...document.querySelectorAll('tr.unit .roomname')].map(short));
  const groups = uniq([...document.querySelectorAll('tr:not(.unit) th, .accommodation-type, [class*=roomtype], [class*=room-type]')]
      .map(short).filter(t => t && t.length < 60));
  const forms = [...document.querySelectorAll('form')].map(f => (f.method || 'get').toUpperCase() + ' ' +
      (f.getAttribute('action') || '').replace(/[0-9a-f]{8}-[0-9a-f-]{27,}/gi, '{uuid}').replace(/\d{2,}/g, '{n}') +
      ' velden=' + uniq([...f.elements].map(e => e.name)).join(','));
  const modals = uniq([...document.querySelectorAll('.modal, [role=dialog]')].map(m => (m.id || m.className) + ': ' +
      uniq([...m.querySelectorAll('h1,h2,h3,h4,.modal-title,label,button')].map(short).filter(t => t && t.length < 50)).join(' | ')));
  const scripts = uniq([...document.querySelectorAll('script[src]')].map(s => s.src.replace(/\?.*/, '')));
  return {buttons, menus, legend, labels, blockClasses, blockAttrs, cellAttrs, cellClasses, unitAttrs, roomNames,
          groups, forms, modals, scripts, blocks: blocks.length, units: unitRows.length};
}"""

# Alle links met hun tekst of titel (ook icoonknoppen), om de helpfunctie te vinden. Links in tabelcellen niet.
_ALL_LINKS_JS = r"""() => [...document.querySelectorAll('a[href], [data-href], [onclick*=help], [onclick*=Help]')]
  .filter(a => !a.closest('td'))
  .map(a => [((a.innerText || '') + ' ' + (a.title || '') + ' ' + (a.getAttribute('aria-label') || '') + ' ' +
              (a.className || '') + ' ' + [...a.querySelectorAll('i,span')].map(i => i.className).join(' ')).trim().replace(/\s+/g, ' ').slice(0, 80),
             a.getAttribute('href') ? new URL(a.getAttribute('href'), location.href).href : (a.getAttribute('data-href') || a.getAttribute('onclick') || '')])"""

# Tekst van een helppagina: het hoofdartikel, anders de hele pagina
_ARTICLE_JS = r"""() => {
  const el = document.querySelector('article, .article, .article-body, [class*=article-content], main, [role=main], .content, #content') || document.body;
  return (el.innerText || '').replace(/\n{3,}/g, '\n\n').trim();
}"""


def _planboard(lh: LighthouseSession, report: list[str]) -> None:
    from datetime import date, timedelta

    page = lh.page
    start = date.today()
    for path in ("/Customer/Planboard", f"/Customer/Planboard/{start.isoformat()}/{(start + timedelta(days=14)).isoformat()}"):
        lh.goto(path)
        _settle(page)
        report.append(_describe(page))
        try:
            info = page.evaluate(_PLANBOARD_JS)
        except Exception as exc:  # noqa: BLE001
            report.append(f"Planbord niet gelezen ({type(exc).__name__})\n")
            continue
        report += [f"### Planbord {_pattern(page.url)}: {info['units']} kamers, {info['blocks']} blokken", ""]
        for key, title in (("buttons", "Knoppen"), ("menus", "Menu-items (ook verborgen contextmenu's)"),
                           ("legend", "Legende"), ("labels", "Labels (naam, kleur)"),
                           ("roomNames", "Kamers (rijkoppen)"), ("groups", "Groepen/kamertypes"),
                           ("blockClasses", "Klassen van de blokken"), ("blockAttrs", "Data-attributen van de blokken"),
                           ("cellClasses", "Klassen van de dagcellen"), ("cellAttrs", "Attributen van de dagcellen"),
                           ("unitAttrs", "Attributen van een kamerrij"), ("forms", "Formulieren"),
                           ("modals", "Vensters (modals) in de pagina"), ("scripts", "Scripts")):
            values = info.get(key) or []
            report.append(f"- {title}: " + (" | ".join(values)[:3000] if values else "geen"))
        report.append("")
    report.append(_skeleton(page))


def _menu(lh: LighthouseSession, report: list[str]) -> list[str]:
    """Menu van de Reservation Manager. Geeft de adressen terug die we mogen beschrijven."""
    page = lh.goto("/Customer/Dashboard")
    _settle(page)
    links = [(t, h) for t, h in _nav_links(page) if h.startswith("http")]
    report += ["## Menu van de Reservation Manager", ""]
    report += [f"- {t!r}: {_pattern(h)}" for t, h in dict.fromkeys(links)] or ["- geen"]
    report.append("")
    base = urlparse(lh.base).netloc
    out = []
    for _, href in links:
        u = urlparse(href)
        if u.netloc == base and not NEVER.search(href) and not GUEST_PAGES.search(u.path) and "Planboard" not in u.path:
            out.append(href.split("#")[0])
    return list(dict.fromkeys(out))


def _settings(lh: LighthouseSession, pages: list[str], report: list[str]) -> None:
    page = lh.page
    report += ["## Pagina's uit het menu en instellingen", ""]
    queue = list(pages)
    seen: set[str] = set()
    base = urlparse(lh.base).netloc
    while queue and len(seen) < MAX_SETTINGS:
        href = queue.pop(0)
        key = _pattern(href)
        if key in seen:
            continue
        seen.add(key)
        try:
            page.goto(href)
            _settle(page)
        except Exception as exc:  # noqa: BLE001
            report.append(f"## {key}\n(fout {type(exc).__name__})\n")
            continue
        report.append(_describe(page))
        # Onderliggende instellingspagina's (submenu): alleen /Customer/Settings/...
        for _, sub in _nav_links(page, menu_only=False):
            u = urlparse(sub)
            if (u.netloc == base and "/Settings" in u.path and not NEVER.search(sub)
                    and not GUEST_PAGES.search(u.path) and _pattern(sub) not in seen):
                queue.append(sub.split("#")[0])


def _help(lh: LighthouseSession, report: list[str]) -> None:
    page = lh.page
    report += ["## Helpfunctie", ""]
    found: list[tuple[str, str]] = []
    for path in ("/Customer/Dashboard", "/Customer/Planboard"):
        lh.goto(path)
        _settle(page)
        try:
            found += [(t, h) for t, h in page.evaluate(_ALL_LINKS_JS) if HELP.search(t + " " + h)]
        except Exception as exc:  # noqa: BLE001
            report.append(f"- links op {path} niet gelezen ({type(exc).__name__})")
        try:  # helpwidgets (Intercom, Zendesk, ...) laden als script
            found += [("script", s) for s in page.evaluate(
                "() => [...document.querySelectorAll('script[src]')].map(s => s.src)") if HELP.search(s)]
        except Exception:  # noqa: BLE001
            pass
    report += [f"- {t!r}: {h[:200]}" for t, h in dict.fromkeys(found)] or ["- geen helplinks gevonden"]
    report.append("")

    starts = [h for t, h in found if h.startswith("http") and t != "script" and urlparse(h).netloc != urlparse(lh.base).netloc]
    starts += HELP_CANDIDATES
    queue: list[str] = list(dict.fromkeys(starts))
    seen: set[str] = set()
    hosts: set[str] = set()
    articles = 0
    report += ["## Helpartikels", ""]
    while queue and len(seen) < MAX_HELP_PAGES:
        url = queue.pop(0).split("#")[0]
        if url in seen or NEVER.search(urlparse(url).path):
            continue
        seen.add(url)
        try:
            resp = page.goto(url)
            _settle(page)
        except Exception as exc:  # noqa: BLE001
            report.append(f"- {url}: fout {type(exc).__name__}")
            continue
        if resp is None or resp.status >= 400 or page.locator("input[type=password]").count():
            report.append(f"- {url}: {resp.status if resp else '?'}{' aanmeldpagina' if resp and page.locator('input[type=password]').count() else ''}")
            continue
        host = urlparse(page.url).netloc
        if not hosts or host in hosts or url in starts:
            hosts.add(host)
        else:
            continue
        title = page.title()[:120]
        try:
            links = page.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => [(a.innerText||'').trim().replace(/\\s+/g,' ').slice(0,100), a.href])")
        except Exception:  # noqa: BLE001
            links = []
        # Artikel: lezen als titel of adres over een onderwerp gaat
        if TOPICS.search(title + " " + urlparse(page.url).path) and re.search(r"article|artikel|/a/|/hc/|/help/|/en/|/nl/", page.url):
            try:
                text = page.evaluate(_ARTICLE_JS)
            except Exception:  # noqa: BLE001
                text = ""
            if len(text) > 200:
                articles += 1
                report += [f"### {title}", f"Adres: {page.url}", "", text[:MAX_ARTICLE_CHARS], ""]
        else:
            report.append(f"- index {page.url} ({title})")
        for text, href in links:
            u = urlparse(href)
            if u.netloc in hosts and href.split("#")[0] not in seen and (TOPICS.search(text + " " + u.path)
                                                                         or re.search(r"categor|section|collection|folder", u.path)):
                queue.append(href)
    report += ["", f"{articles} artikels gelezen, {len(seen)} pagina's bezocht.", ""]


_SCRIPT_KEYS = re.compile(r"Planboard/\w+|Reservation\w*/\w+|drop|drag|move|accom+odation|unitid|changeunit|"
                          r"OutOfOrder\w*|url\s*:", re.I)


def _mask(snippet: str, name: str) -> str:
    """Tekst tussen aanhalingstekens maskeren, behalve adressen en veldnamen (geen gastgegevens in de uitvoer)."""
    return re.sub(r"(['\"])([^'\"]{0,200})\1",
                  lambda q: q.group(0) if re.fullmatch(r"[\w/.\-{}:#\[\]=&?]*", q.group(2))
                  and (name != "inline" or "/" in q.group(2)) else q.group(1) + "~" + q.group(1), snippet)


def _scripts(lh: LighthouseSession, report: list[str]) -> None:
    """De scripts van het planbord (eigen site) lezen: welke adressen en velden het planbord gebruikt bij verslepen
    naar een andere kamer en bij buiten dienst. Alleen code, geen gastgegevens; er wordt niets verstuurd."""
    from datetime import date, timedelta

    page = lh.page
    start = date.today()
    lh.goto(f"/Customer/Planboard/{start.isoformat()}/{(start + timedelta(days=14)).isoformat()}")
    _settle(page)
    try:  # Cloudflare-controle ("Just a moment"): wachten tot het planbord er echt staat
        page.wait_for_selector(".planned-accommodation, [data-unit]", timeout=60000)
    except Exception:  # noqa: BLE001 - toch tonen wat er is
        report.append(f"Planbord niet geladen (titel: {page.title()[:80]})")
    _settle(page)
    host = urlparse(lh.base).netloc
    srcs = page.evaluate("() => [...document.querySelectorAll('script[src]')].map(s => s.src)")
    inline = page.evaluate("() => [...document.querySelectorAll('script:not([src])')].map(s => s.textContent)")
    report += ["## Scripts van het planbord (adressen en velden)", ""]
    bodies = [("inline", "\n".join(inline))]
    for src in srcs:
        if (urlparse(src).netloc != host and "lighthouse" not in urlparse(src).netloc and "stardekk" not in src) \
                or re.search(r"jquery|bootstrap|moment|vendor|polyfill|cdn-cgi|challenge", src, re.I):
            continue
        try:
            bodies.append((urlparse(src).path, page.request.get(src).text()))
        except Exception as exc:  # noqa: BLE001
            report.append(f"- {src}: fout {type(exc).__name__}")
    for name, body in bodies:
        hits = []
        for m in _SCRIPT_KEYS.finditer(body):
            a = max(0, m.start() - 160)
            snippet = re.sub(r"\s+", " ", body[a:m.end() + 260])
            snippet = _mask(snippet, name)
            if not any(snippet[:80] in h for h in hits):
                hits.append(snippet)
        # Wat er gebeurt bij loslaten na verslepen: het hele stuk na droppable( en draggable( (lang venster)
        for m in re.finditer(r"droppable\(\{|draggable\(\{|AccommodationChange|ChangeUnit|MoveReservation", body):
            hits.insert(0, "LANG: " + _mask(re.sub(r"\s+", " ", body[max(0, m.start() - 200):m.end() + 3500]), name))
        report.append(f"### {name} ({len(body)} tekens, {len(hits)} plaatsen)")
        report += [f"- `{h}`" for h in hits[:80]]
        report.append("")


def explore(lh: LighthouseSession, extra: list[str], report: list[str]) -> str:
    """Vult report aan terwijl het loopt: bij een fout blijft wat al gevonden werd bewaard."""
    page = lh.page
    rec = _Recorder()
    page.on("response", rec)
    report += ["# Lighthouse Reservation Manager: verkenning (alleen gelezen, geen gastgegevens)", ""]
    if extra == ["scripts"]:  # alleen de scripts van het planbord (workflow: args = scripts)
        steps = (lambda: _scripts(lh, report),)
    else:
        steps = (lambda: _planboard(lh, report),
                 lambda: _settings(lh, _menu(lh, report) + extra, report),
                 lambda: _help(lh, report))
    for step in steps:
        try:
            step()
        except Exception as exc:  # noqa: BLE001 - volgende stap toch proberen
            report.append(f"\nSTAP GESTOPT: {type(exc).__name__}: {str(exc)[:300]}\n")
    report.append(rec.md())
    return "\n".join(report)


def main() -> None:
    p = argparse.ArgumentParser(description="Reservation Manager verkennen (alleen lezen, geen gastgegevens)")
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

        key = guests.save_evidence(args.hotel_id, PART, {"part": PART, "why": "verkenning Reservation Manager"},
                                   text, keep=1000)
        print(f"Bewaard in de opslag: {key}", flush=True)
    print(f"Klaar: {OUT}/structuur.md (niets gewijzigd, {len(text)} tekens).", flush=True)


if __name__ == "__main__":
    main()
