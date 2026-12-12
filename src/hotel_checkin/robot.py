"""De Lighthouse-robot als los programma (container in Azure Container Apps).

Wordt gestart door de Function App: bij een meldingsmail, een gevraagde ontbijt- of kuislijst, de knop "Robot nu
draaien" op de opvolgpagina, en als vangnet om de [robot] check_minutes (processes/robot_schedule.py). De job heeft
geen eigen schema in Azure (kost: geen container die start om niets te doen).

    python -m hotel_checkin.robot                  # alle hotels, sinds de nieuwste opgeslagen boeking
    python -m hotel_checkin.robot --hotel lucca --hours 48

Nieuwe boekingen komen normaal meteen binnen via de meldingsmail (processes/mail_trigger.py); het vangnet vangt op
wat geen mail kreeg. Elke start zet ROBOT_MANUAL=1: alle hotels worden gelezen. Staan alle hoofdschakelaars van een
hotel uit (bevroren), dan opent de robot Lighthouse niet voor dat hotel.

Elke run zoekt nieuwe reservaties (en leest van nieuwe meteen de contactgegevens). Om de zoveel
uur ([robot] contact_refresh_hours in het hotelbestand, standaard 2) leest hij ook de
contactgegevens opnieuw van reservaties die binnenkort aankomen en nog geen e-mailadres hebben.

Zonder --hours leest de robot alles sinds de nieuwste boeking die al opgeslagen is (min 1 uur
marge), of de laatste 30 dagen als er nog niets opgeslagen is. Had de vorige run een fout of
overgeslagen rijen, dan leest hij dezelfde periode opnieuw.
"""

from __future__ import annotations

import time

PROCESS_STARTED = time.time()  # zo vroeg mogelijk: begin van de container (vóór de zware imports)

import argparse
import logging
import os
import sys
from datetime import UTC, datetime, timedelta

from hotel_checkin.core.config import hotel_setting
from hotel_checkin.core.hotels import list_hotels
from hotel_checkin.guests import repository as guests
from hotel_checkin.pms import lighthouse
from hotel_checkin.processes import maintenance, new_reservation, refresh_contacts


def _since(hotel_id: str, hours: int | None) -> datetime:
    """Vanaf welke boekdatum lezen.

    - Met --hours: een vast aantal uren terug.
    - Had de vorige run een fout of overgeslagen rijen: opnieuw vanaf dezelfde datum, zodat die
      rijen nog eens geprobeerd worden (bestaande reservaties worden gewoon bijgewerkt).
    - Anders: de nieuwste opgeslagen boeking (min 1 uur marge), of 30 dagen als er nog niets is.
    """
    now = datetime.now(UTC)
    if hours:
        return now - timedelta(hours=hours)
    runs = guests.robot_runs(hotel_id, limit=1, task=new_reservation.TASK)
    if runs and runs[0].get("since") and (not runs[0].get("ok") or int(runs[0].get("skipped") or 0)):
        return datetime.fromisoformat(runs[0]["since"])
    booked = [r.booked_at for r in guests.list_reservations(hotel_id) if r.booked_at]
    if booked:
        return max(booked) - timedelta(hours=1)
    return now - timedelta(days=30)


SESSION_KEY = "lighthouse_session"  # vroeger in RobotState; nu in de sessiekluis (core/session_vault.py)


def _session_secret(hotel_id: str) -> str:
    return f"{hotel_id}-lighthouse-session"


def _restore_session(hotel_id: str) -> None:
    """De container begint altijd leeg: de sessiecookies van Lighthouse van de vorige run terugzetten,
    zodat de robot niet bij elke run opnieuw aanmeldt (ongeveer 25 seconden per run). Is de sessie
    verlopen, dan meldt de robot gewoon opnieuw aan. Bewaard in de aparte sessiekluis (Key Vault)."""
    from hotel_checkin.core import session_vault
    from hotel_checkin.pms.lighthouse_browser import state_file

    if not session_vault.available():
        return  # codespace: het bestand blijft gewoon staan
    try:
        data = session_vault.get(_session_secret(hotel_id))
        path = state_file(hotel_id)
        if data and not path.exists():
            path.write_text(data)
    except Exception:
        logging.warning("%s: sessie van Lighthouse niet teruggezet", hotel_id, exc_info=True)


def _store_session(hotel_id: str) -> None:
    """Alleen de cookies bewaren (geen localStorage), zodat het in één geheim past. Alleen als ze
    veranderden (elke wijziging is een nieuwe versie van het geheim)."""
    import json

    from hotel_checkin.core import session_vault
    from hotel_checkin.pms.lighthouse_browser import state_file

    if not session_vault.available():
        return
    try:
        if guests.get_state(hotel_id, SESSION_KEY):  # eenmalig: oude kopie uit de tabel wissen
            guests.delete_state(hotel_id, SESSION_KEY)
        path = state_file(hotel_id)
        if not path.exists():
            return
        data = json.dumps({"cookies": json.loads(path.read_text()).get("cookies", []), "origins": []})
        if data != session_vault.get(_session_secret(hotel_id)) and not session_vault.put(_session_secret(hotel_id), data):
            logging.warning("%s: sessie van Lighthouse te groot om te bewaren", hotel_id)
    except Exception:
        logging.warning("%s: sessie van Lighthouse niet bewaard", hotel_id, exc_info=True)


SKIP_TASK = "robot"  # regel in het robotlog als een run niets doet (overgeslagen of al een andere bezig)
LOCK_KEY = "robot_running"
LOCK_MINUTES = 35  # een run duurt hoogstens 30 minuten (time-out van de job); ouder = vastgelopen


def _other_run(hotel_id: str, me: str) -> str | None:
    """Is er voor dit hotel al een andere run bezig? Geeft de uitleg terug, anders None (en dan is deze run
    nu de lopende)."""
    import json

    raw = guests.get_state(hotel_id, LOCK_KEY)
    if raw:
        try:
            other = json.loads(raw)
            started = datetime.fromisoformat(other["started"])
        except Exception:  # noqa: BLE001 - onleesbaar: negeren
            other, started = None, None
        if other and other.get("run") != me and datetime.now(UTC) - started < timedelta(minutes=LOCK_MINUTES):
            from hotel_checkin.core import clock

            return (f"run overgeslagen: een andere run ({other.get('run') or 'zonder naam'}) is nog bezig sinds "
                    f"{started.astimezone(clock.tz(hotel_id)):%H:%M}; die doet het werk")
    guests.set_state(hotel_id, LOCK_KEY, json.dumps({"run": me, "started": datetime.now(UTC).isoformat()}))
    return None


def _refresh_due(hotel_id: str) -> bool:
    """Is het tijd om de contactgegevens opnieuw na te lezen? Altijd als een melding erom vroeg."""
    from hotel_checkin.processes import refresh_requests

    if refresh_requests.requested(hotel_id):
        return True
    from hotel_checkin.core import clock, workflow
    from hotel_checkin.processes import booking_payout

    cfg, today = workflow.config(hotel_id), clock.today(hotel_id)
    from hotel_checkin.processes import pms_sync

    stored = guests.list_reservations(hotel_id)
    if any(booking_payout.candidate(r, cfg, today) or pms_sync.candidate(r) for r in stored):
        return True  # iets te schrijven in Lighthouse (overschrijving, pincode, status): niet wachten
    from hotel_checkin.processes import breakfast_labels

    if breakfast_labels.due(hotel_id, today):
        return True  # label ONTBIJT te zetten
    from hotel_checkin.processes import daily_lists

    if daily_lists.pending_reads(hotel_id):
        return True  # ontbijt- of kuislijst gevraagd: eerst de reservaties van die dag nalezen
    from hotel_checkin.processes import pay_requests

    if pay_requests.due(hotel_id, today):
        return True  # betaalverzoek te maken
    from hotel_checkin.processes import stairs_memo

    if stairs_memo.due(hotel_id, today):
        return True  # moeilijk ter been in de interne memo te zetten
    from hotel_checkin.processes import pms_health

    if pms_health.due(hotel_id, today):
        return True  # zelftest van Lighthouse (één keer per dag)
    hours = float(hotel_setting(hotel_id, "ROBOT_CONTACT_REFRESH_HOURS", default="2", shared=False))
    runs = [r for r in guests.robot_runs(hotel_id, task=refresh_contacts.TASK)
            if r.get("ok") and not (r.get("error") or "").startswith(IDLE_PREFIX)]  # alleen echte nalezingen
    if not runs:
        return True
    last = datetime.fromisoformat(runs[0]["started_at"])
    # 5 minuten marge, zodat een run op schema net na het uur niet een beurt overslaat
    return datetime.now(UTC) - last >= timedelta(hours=hours) - timedelta(minutes=5)


IDLE_PREFIX = "niet aan de beurt"  # regel van Reservaties bijwerken zonder nalezing (telt niet als vorige keer)


def _refresh_idle_note(hotel_id: str) -> str:
    """Waarom 'Reservaties bijwerken' in deze run niets doet: om de zoveel uur, en wanneer de volgende keer."""
    from hotel_checkin.core import clock

    hours = float(hotel_setting(hotel_id, "ROBOT_CONTACT_REFRESH_HOURS", default="2", shared=False))
    runs = [r for r in guests.robot_runs(hotel_id, task=refresh_contacts.TASK)
            if r.get("ok") and not (r.get("error") or "").startswith(IDLE_PREFIX)]
    if not runs:
        return f"{IDLE_PREFIX}: reservaties worden om de {hours:g} uur bijgewerkt"
    last = datetime.fromisoformat(runs[0]["started_at"]).astimezone(clock.tz(hotel_id))
    nxt = last + timedelta(hours=hours) - timedelta(minutes=5)
    return (f"{IDLE_PREFIX}: om de {hours:g} uur (instelling Robot), vorige keer om {last:%H:%M}, "
            f"volgende vanaf {nxt:%H:%M}. Niets te schrijven in Lighthouse")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--hotel", default=os.environ.get("ROBOT_HOTEL") or None)
    p.add_argument("--hours", type=int, default=None)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from hotel_checkin.core import run_context

    run_context.start(PROCESS_STARTED, os.environ.get("CONTAINER_APP_JOB_EXECUTION_NAME", ""))
    logging.info("run %s: proces gestart, %.1f s voor de code klaar was",
                 os.environ.get("CONTAINER_APP_JOB_EXECUTION_NAME", "lokaal"), time.time() - PROCESS_STARTED)

    failed = False
    from hotel_checkin.core import progress

    for hotel_id in [args.hotel] if args.hotel else list_hotels():
        progress.step(hotel_id, SKIP_TASK, "robot gestart in Azure, check-in-formulieren nakijken", force=True)
        from hotel_checkin.processes import daily_lists, send_messages

        if not send_messages.robot_needed(hotel_id) and not daily_lists.pending_reads(hotel_id):
            # Bevroren (bv. TST als PRD goed loopt): Lighthouse niet openen, behalve voor een gevraagde lijst
            guests.log_robot_run(hotel_id, SKIP_TASK, datetime.now(UTC), True, 0, 0,
                                 "alle hoofdschakelaars staan uit: de robot doet niets (omgeving bevroren)")
            progress.done(hotel_id)
            continue
        reading = send_messages.switch(hotel_id, "reservaties")
        # Vangnet: ingevulde check-in-formulieren die niet in de reservatie staan, opnieuw toepassen.
        # Normaal gebeurt dat meteen bij het indienen; hier alleen nakijken (bij elke run, ook als vangnet-uur).
        try:
            from hotel_checkin.checkin import service as checkin_service

            fixed = checkin_service.reapply_forms(hotel_id)
            if fixed:
                logging.warning("%s: %d check-in-formulier(en) opnieuw toegepast", hotel_id, fixed)
        except Exception:
            logging.exception("%s: formulieren nakijken mislukt", hotel_id)
        me = os.environ.get("CONTAINER_APP_JOB_EXECUTION_NAME", "") or f"lokaal-{os.getpid()}"
        # Wanneer de robot draait, beslist alleen de Function App (processes/robot_schedule.py): geen eigen schema hier
        skip = _other_run(hotel_id, me)
        if skip:
            logging.info("%s: %s", hotel_id, skip)
            guests.log_robot_run(hotel_id, SKIP_TASK, datetime.now(UTC), True, 0, 0, skip)
            if "andere run" not in skip:
                progress.done(hotel_id)  # de andere run houdt zijn eigen live regel
            continue
        progress.step(hotel_id, new_reservation.TASK, "aanmelden bij Lighthouse", force=True)
        since = _since(hotel_id, args.hours)
        _restore_session(hotel_id)
        try:
            if reading:
                new = new_reservation.run(hotel_id, since)
                logging.info("%s: %s nieuwe reservaties", hotel_id, new)
            else:
                guests.log_robot_run(hotel_id, new_reservation.TASK, datetime.now(UTC), True, 0, 0,
                                     "schakelaar Reservaties lezen staat uit: geen nieuwe reservaties gelezen")
            # Eenmalig: oudere boekingen voor toekomstige verblijven (processes/backfill.py), verdeeld over runs
            from hotel_checkin.processes import backfill

            if reading and not backfill.done(hotel_id):
                with lighthouse.connect(hotel_id) as lh:
                    backfill.run(hotel_id, lh)
            # Gasten synchroniseren: één keer per dag mee in een run die toch al draait (geen eigen schema)
            if maintenance.due(hotel_id):
                progress.step(hotel_id, maintenance.TASK, "gasten synchroniseren en oude gegevens opruimen")
                maintenance.run(hotel_id)
            maintenance.merge_once(hotel_id)
            if _refresh_due(hotel_id):
                found = refresh_contacts.run(hotel_id)
                logging.info("%s: %s e-mailadressen gevonden bij nalezen", hotel_id, found)
            else:
                # Niets te schrijven en nalezen nog niet aan de beurt: toch per taak zeggen waarom niets gebeurde
                from hotel_checkin.processes import booking_payout, breakfast_labels, pay_requests

                booking_payout.log_idle(hotel_id)
                pay_requests.log_run(hotel_id, datetime.now(UTC), {"todo": 0, "made": [], "errors": [], "left": 0})
                breakfast_labels.log_idle(hotel_id)
                guests.log_robot_run(hotel_id, refresh_contacts.TASK, datetime.now(UTC), True, 0, 0,
                                     _refresh_idle_note(hotel_id))
            # Eigen Reservation Manager (fase 1): het planbord overnemen, om de [planbord] minuten
            from hotel_checkin.processes import planboard_mirror, planboard_sync

            mirrored = False
            if planboard_mirror.pending(hotel_id):
                # Labels en kamerwissels van ons planbord, ook in Lighthouse ([naar_lighthouse] labels, kamer)
                progress.step(hotel_id, planboard_mirror.TASK, "wijzigingen van het planbord naar Lighthouse")
                mirrored = planboard_mirror.run(hotel_id)["done"] > 0
            if reading and (mirrored or planboard_sync.due(hotel_id)):
                progress.step(hotel_id, planboard_sync.TASK, "planbord overnemen in de eigen Reservation Manager")
                planboard_sync.run(hotel_id)
            # Reservaties ook uit de Channel Manager ([reservaties] bron = beide): bewaren en vergelijken
            from hotel_checkin.processes import cm_import

            if reading and cm_import.enabled(hotel_id):
                progress.step(hotel_id, cm_import.TASK, "reservaties uit de Channel Manager lezen en vergelijken")
                cm_import.run(hotel_id)
            # Log van de robot opruimen (standaard 30 dagen, instelling ROBOT_LOG_DAYS)
            progress.step(hotel_id, SKIP_TASK, "afronden: robotlog opruimen, sessie van Lighthouse bewaren", force=True)
            guests.prune_robot_runs(hotel_id, int(os.environ.get("ROBOT_LOG_DAYS") or 30))
        except Exception:
            logging.exception("%s: robot mislukt", hotel_id)
            failed = True
        finally:
            _store_session(hotel_id)
            guests.delete_state(hotel_id, LOCK_KEY)  # deze run is klaar
            progress.finish(hotel_id, "klaar met een fout, zie het robotlog; Azure sluit de robot af" if failed
                            else "klaar: alle taken gedaan, Azure sluit de robot af")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
