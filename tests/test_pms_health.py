"""Zelftest van Lighthouse: probleem -> bewijs, niets meer schrijven, rode waarschuwing; opgelost -> weer schrijven."""

from datetime import date

import pytest

from hotel_checkin.core import safety
from hotel_checkin.guests import repository as repo
from hotel_checkin.pms import lighthouse
from hotel_checkin.processes import oversight, pms_health


@pytest.fixture(autouse=True)
def memory(monkeypatch):
    repo.use_memory_store()
    pms_health._cache.clear()
    monkeypatch.setattr(pms_health.clock, "today", lambda h: date(2026, 11, 9))


def _test(monkeypatch, broken: bool):
    def fake(hotel_id, lh, sample, day):
        parts = [{"part": "reservatielijst", "ok": True, "why": "", "html": ""},
                 {"part": "detailpagina", "ok": not broken, "why": "blok Interne memo niet gevonden" if broken else "",
                  "html": "<html>nieuwe pagina</html>" if broken else ""},
                 {"part": "planbord", "ok": True, "why": "", "html": ""}]
        return parts
    monkeypatch.setattr(lighthouse, "self_test", fake)


def test_once_a_day(monkeypatch):
    _test(monkeypatch, False)
    assert pms_health.due("lucca")
    st = pms_health.run("lucca", object())
    assert st["ok"] and not pms_health.due("lucca") and not pms_health.blocked("lucca")


def test_change_blocks_writes_keeps_evidence_and_warns(monkeypatch):
    _test(monkeypatch, True)
    st = pms_health.run("lucca", object())
    assert st["ok"] is False and pms_health.blocked("lucca")
    assert not safety.may_write_pms("lucca", "Anna", "Peeters")  # PRD, maar Lighthouse veranderd: niets schrijven
    ev = repo.evidence_list("lucca")
    assert ev[0]["part"] == "detailpagina" and repo.get_evidence("lucca", ev[0]["key"]) == "<html>nieuwe pagina</html>"
    warn = oversight.health_warning("lucca")
    assert warn.startswith("LIGHTHOUSE IS VERANDERD")
    assert oversight.monitor_banner("lucca", {})["kind"] == "change"
    html = oversight.report.overview_html("t", [], [], "/m", banners=[("red", warn)])
    assert "#B42318" in html and "LIGHTHOUSE IS VERANDERD" in html
    # Opgelost (bv. na een herstelling): de volgende zelftest is in orde, de robot mag weer schrijven
    _test(monkeypatch, False)
    pms_health.run("lucca", object())
    assert not pms_health.blocked("lucca") and safety.may_write_pms("lucca", "Anna", "Peeters")
    assert oversight.health_warning("lucca") is None


def _outage(monkeypatch):
    def fake(hotel_id, lh, sample, day):
        return [{"part": "reservatielijst", "ok": False, "why": "geen enkele reservatie gelezen op de eerste pagina",
                 "html": "<html>522</html>", "outage": True},
                {"part": "detailpagina", "ok": False, "why": "geen kamers gevonden", "html": "", "outage": True},
                {"part": "planbord", "ok": False, "why": "planbord niet geopend (522)", "html": "", "outage": True}]
    monkeypatch.setattr(lighthouse, "self_test", fake)


def _age(minutes: int, *keys: str) -> None:
    import json
    from datetime import UTC, datetime, timedelta

    st = pms_health.state("lucca")
    for k in keys:
        st[k] = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    repo.set_state("lucca", pms_health.STATE, json.dumps(st))
    pms_health._cache.clear()


def test_outage_is_no_change_no_block_no_repair(monkeypatch):
    """Lighthouse onbereikbaar (Cloudflare 522, 03/12/2026): geen blokkering, geen herstelrobot, later opnieuw."""
    asked = []
    monkeypatch.setattr(oversight, "settings", lambda h: {"monitoring": True})
    from hotel_checkin.processes import repair

    monkeypatch.setattr(repair, "request", lambda h, f: asked.append(f) or "gevraagd")
    _outage(monkeypatch)
    st = pms_health.run("lucca", object())
    assert st.get("ok") is not False and not pms_health.blocked("lucca") and not asked
    assert safety.may_write_pms("lucca", "Anna", "Peeters") and oversight.health_warning("lucca") is None
    assert repo.evidence_list("lucca") == []
    assert not pms_health.due("lucca")  # niet meteen opnieuw
    _age(31, "outage_at")
    assert pms_health.due("lucca")  # na RETRY_MINUTES wel
    _test(monkeypatch, False)
    st = pms_health.run("lucca", object())
    assert st["ok"] and "outage_at" not in st and not pms_health.due("lucca")


def test_blocked_retries_same_day(monkeypatch):
    """Geblokkeerd: niet wachten tot de volgende dag, maar om de RETRY_MINUTES opnieuw."""
    from hotel_checkin.processes import repair

    monkeypatch.setattr(repair, "request", lambda h, f: "gevraagd")
    _test(monkeypatch, True)
    pms_health.run("lucca", object())
    assert pms_health.blocked("lucca") and not pms_health.due("lucca")
    _age(31, "checked_at")
    assert pms_health.due("lucca")
    _test(monkeypatch, False)
    pms_health.run("lucca", object())
    assert not pms_health.blocked("lucca") and not pms_health.due("lucca")


def test_outage_page_recognised():
    cf = ('<!DOCTYPE html><html><head><title>mylighthouse.com | 522: Connection timed out</title></head>'
          '<body>Visit cloudflare.com for more information.</body></html>')
    assert lighthouse.is_outage(cf)
    assert lighthouse.is_outage("", 502)
    assert not lighthouse.is_outage("<html><head><title>Reservering 512</title></head><body>/Customer/</body></html>")
    assert not lighthouse.is_outage("<html><head><title>Planbord</title></head></html>", 200)


def test_outage_mail_differs_from_change_mail(monkeypatch):
    """Onbereikbaar en veranderd zijn twee verschillende mails en balken (vraag Frederic, 03/12/2026)."""
    from hotel_checkin.core.models import Channel, SendResult

    mails = []
    monkeypatch.setenv("APP_ENV", "tst")
    monkeypatch.setattr(oversight.email, "send_email",
                        lambda to, subject, html_body, **k: mails.append(subject) or SendResult(Channel.EMAIL, to, True))
    monkeypatch.setattr(oversight, "_check_webhooks", lambda h, st: [])
    _outage(monkeypatch)
    pms_health.run("lucca", object())
    since = pms_health.outage_since("lucca")
    assert oversight.outage_warning("lucca").startswith("LIGHTHOUSE IS ONBEREIKBAAR")
    assert oversight.health_warning("lucca") is None
    banner = oversight.monitor_banner("lucca", {})
    assert banner["kind"] == "outage" and banner["lines"][0].startswith("LIGHTHOUSE IS ONBEREIKBAAR")
    oversight.run("lucca")
    assert [m for m in mails if "onbereikbaar" in m and "veranderd" in m]  # "Lighthouse is onbereikbaar (niet veranderd)"
    assert not [m for m in mails if "Lighthouse is veranderd" in m]
    n = len(mails)
    _age(31, "outage_at")
    pms_health.run("lucca", object())  # nog steeds weg: zelfde onderbreking, geen tweede mail
    assert pms_health.outage_since("lucca") == since
    oversight.run("lucca")
    assert len([m for m in mails[n:] if "onbereikbaar" in m]) == 0
    # Weer bereikbaar: mail "weer bereikbaar", gewone dagelijkse zelftest
    _test(monkeypatch, False)
    pms_health.run("lucca", object())
    assert pms_health.outage_since("lucca") is None and oversight.outage_warning("lucca") is None
    oversight.run("lucca")
    assert [m for m in mails if "weer bereikbaar" in m] and not pms_health.due("lucca")
