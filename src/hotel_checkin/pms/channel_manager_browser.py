"""Browsersessie voor de Lighthouse Channel Manager (vroeger Cubilis), per hotel.

De Channel Manager staat op een eigen adres (channelmanager.mylighthouse.com) maar gebruikt dezelfde
Lighthouse-aanmelding (app.mylighthouse.com) als de Reservation Manager. Daarom meldt deze sessie aan via
LighthouseSession (robotgebruiker, wachtwoord en MFA-code uit Key Vault, bewaarde cookies) en opent ze daarna
de pagina's van de Channel Manager in hetzelfde browservenster.

    adres: config/hotels/<hotel_id>.toml, [channelmanager] base_url (standaard channelmanager.mylighthouse.com)

Afspraken (zoals lighthouse_browser.py):
- Pagina's volledig laten laden door na te gaan of wat nodig is er staat, niet met vaste wachttijden.
- Dit bestand leest alleen. De voorwaarden van de Channel Manager aanvaardt de robot nooit zelf: zolang de
  robotgebruiker ze niet aanvaard heeft, stuurt elke pagina door naar /Customer/Conditions en geeft deze sessie
  de fout ChannelManagerTermsRequired.
"""

from __future__ import annotations

from pathlib import Path

from hotel_checkin.core.config import hotel_setting
from hotel_checkin.pms.lighthouse_browser import LighthouseSession

DEFAULT_BASE_URL = "https://channelmanager.mylighthouse.com"
CONDITIONS_PATH = "/Customer/Conditions"


class ChannelManagerTermsRequired(RuntimeError):
    """De robotgebruiker moet eerst de algemene voorwaarden van de Channel Manager aanvaarden (door een mens)."""


def base_url(hotel_id: str) -> str:
    return hotel_setting(hotel_id, "CHANNELMANAGER_BASE_URL", default=DEFAULT_BASE_URL).rstrip("/")


class ChannelManagerSession:
    """Gebruik:
        with ChannelManagerSession("lucca") as cm:
            page = cm.goto("/Customer/Reservations")
            rm = cm.lh   # dezelfde aangemelde sessie voor de Reservation Manager (bv. Instellingen > Distributie)
    """

    def __init__(self, hotel_id: str, headless: bool = True, debug_dir: Path | None = None,
                 lh: LighthouseSession | None = None):
        """lh: een al geopende sessie van de Reservation Manager hergebruiken (zelfde aanmelding, geen tweede
        browser); die wordt dan niet geopend of gesloten door deze sessie."""
        self.hotel_id = hotel_id
        self.base = base_url(hotel_id)
        self._own = lh is None
        self.lh = lh or LighthouseSession(hotel_id, headless=headless, debug_dir=debug_dir)

    @property
    def page(self):
        return self.lh.page

    @property
    def timings(self) -> dict[str, float]:
        return self.lh.timings

    def __enter__(self) -> ChannelManagerSession:
        if self._own:
            self.lh.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        if self._own:
            self.lh.__exit__(*exc)

    def _check_conditions(self) -> None:
        if CONDITIONS_PATH.lower() in self.page.url.lower():
            raise ChannelManagerTermsRequired(
                "De Channel Manager vraagt de robotgebruiker eerst de algemene voorwaarden te aanvaarden "
                f"({self.base}{CONDITIONS_PATH}). Meld aan als de robotgebruiker en aanvaard ze; de robot doet dat niet zelf.")

    def goto(self, path: str, ready: str | None = None, timeout: int = 20_000):
        """Open een pagina van de Channel Manager en wacht tot ze geladen is (ready: JavaScript-voorwaarde).
        Sessie verlopen: opnieuw aanmelden via Lighthouse en nog eens proberen."""
        page = self.page
        page.goto(self.base + path)
        if self.lh._on_login_page():
            self.lh.login()
            page = self.page
            page.goto(self.base + path)
        self._check_conditions()
        self.lh._wait_loaded(ready, timeout)
        return page

    def get_json(self, path: str, params: dict | None = None):
        """Een achtergrondverzoek (XHR) van de Channel Manager rechtstreeks opvragen, met de cookies van de sessie.
        Alleen GET (lezen)."""
        resp = self.page.request.get(self.base + path, params=params or {},
                                     headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
        if CONDITIONS_PATH.lower() in resp.url.lower():
            raise ChannelManagerTermsRequired(f"{path}: voorwaarden van de Channel Manager nog niet aanvaard")
        if not resp.ok:
            raise RuntimeError(f"{path}: antwoord {resp.status}")
        return resp.json()
