"""Lokale testserver voor het check-in-formulier en de opvolgpagina, zonder Azure.

Start in de codespace:
    python -m hotel_checkin.checkin.devserver

Open daarna de link die verschijnt (Codespaces stuurt poort 8080 door).
Opvolgpagina: /monitor/ (lokaal zonder login; de knop "Robot nu draaien" leest Lighthouse, alleen lezen).
De opslag zit in het geheugen met twee voorbeeldreservaties; alles verdwijnt bij het stoppen.
Wil je tegen de echte opslag testen: start met --azure (gebruikt STORAGE_TABLE_ENDPOINT).
"""

from __future__ import annotations

import json
import mimetypes
import sys
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hotel_checkin.admin import service as admin
from hotel_checkin.checkin import service
from hotel_checkin.core.models import Guest, Reservation, ReservationStatus
from hotel_checkin.guests import repository as repo

ROOT_WEB = Path(__file__).resolve().parents[3] / "web"
WEB = ROOT_WEB / "checkin"
ADMIN_WEB = ROOT_WEB / "admin"
PORT = 8080


def seed_planboard(today: date) -> None:
    """Voorbeeldplanbord (eigen Reservation Manager): enkele kamers met verblijven, labels en buiten dienst."""
    from hotel_checkin.rm import store

    rooms = [("u20", "20", "FAMILY APARTMENT"), ("u2", "2", "HISTORICAL SUITE"), ("u11", "11", "SUPERIOR DOUBLE ROOM"),
             ("u14", "14", "SMALL DOUBLE ROOM"), ("u16", "16", "TWIN ROOM"), ("u17", "17", "DOUBLE ROOM")]
    store.save_rooms("lucca", [{"unit": u, "room": r, "name": n, "position": i} for i, (u, r, n) in enumerate(rooms)])
    d = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    stays = [("a1", "DEMO-1", "u20", -2, 2, 4, ["BABY BED", "ONTBIJT"], "Walsh Julie"),
             ("a2", "x2", "u20", 2, 6, 3, ["SPECIAAL VERZOEK"], "Duell Deon"),
             ("a3", "x3", "u2", -1, 1, 1, ["ONTBIJT"], "Buckley Ann"),
             ("a4", "x4", "u2", 1, 2, 2, ["ONTBIJT", "SPECIAAL VERZOEK"], "Hanegreefs Talitha"),
             ("a5", "x5", "u11", 0, 3, 2, [], "Morris Chris"),
             ("a6", "x6", "u14", 3, 4, 2, ["LATE ARRIVAL", "NIET VERPLAATSEN"], "Dyess Janet"),
             ("a7", "x7", "u16", 0, 1, 2, ["DOUBLE OPMAKEN"], "Doswell David"),
             ("a8", "x8", "", 5, 7, 2, [], "Niet Geplaatst")]
    rows = [{"id": a, "reservation": r, "unit": u, "room": "", "arrival": d(f), "departure": d(t), "persons": p,
             "labels": lb, "guest_name": g} for a, r, u, f, t, p, lb, g in stays]
    rows.append({"id": "ooo-u17", "kind": "out_of_order", "reservation": "", "unit": "u17", "room": "17",
                 "arrival": d(-3), "departure": d(40)})
    store.replace_stays("lucca", d(-30), d(60), rows)
    from hotel_checkin.processes import planboard_sync

    repo.set_state("lucca", planboard_sync.LABELS_STATE, json.dumps(
        ["BABY BED", "DOUBLE OPMAKEN", "LATE ARRIVAL", "NIET VERPLAATSEN", "ONTBIJT", "SPECIAAL VERZOEK", "UPGRADE"]))


def seed() -> None:
    today = date.today()
    seed_planboard(today)
    repo.save_reservation(Reservation(
        hotel_id="lucca", reservation_id="DEMO-1", token="demo",
        guest=Guest("Anna", "Peeters", "anna@example.com", None, "nl", country="BE"),
        arrival=today + timedelta(days=14), departure=today + timedelta(days=16),
        room_type="Superior Double", source="Booking.com"))
    repo.save_reservation(Reservation(
        hotel_id="lucca", reservation_id="DEMO-3", token="nieuw",
        guest=Guest("Klaus", "Becker", None, None, "de", country="DE"),
        arrival=today + timedelta(days=30), departure=today + timedelta(days=33),
        room_type="Historical Suite", source="Expedia"))
    repo.save_reservation(Reservation(
        hotel_id="lucca", reservation_id="DEMO-2", token="annule", status=ReservationStatus.CANCELLED,
        guest=Guest("Pierre", "Dubois", "pierre@example.com", None, "fr", country="FR"),
        arrival=today + timedelta(days=3), departure=today + timedelta(days=5)))
    # Voor de ontbijt- en kuislijst (morgen): vertrek, blijvers en een aankomst
    for rid, rooms, a, d, n, rate, remark in (
            ("DEMO-4", ["20"], -1, 1, 2, "STANDARD RATE BREAKFAST INCL", None),
            ("DEMO-5", ["23"], -1, 3, 2, "NRF BREAKFAST EXCL", "1 pax glutenfree"),
            ("DEMO-6", ["12"], 1, 2, 3, "STANDARD RATE BREAKFAST EXCL", "Please a baby cot."),
            ("DEMO-7", ["31", "32"], 0, 3, 4, "NRF BREAKFAST INCL", "Romantische versiering")):
        r = Reservation(hotel_id="lucca", reservation_id=rid, guest=Guest("Demo", rid, None, None, "nl"),
                        arrival=today + timedelta(days=a), departure=today + timedelta(days=d), rooms=rooms,
                        guest_count=n, rate_plan=rate, remarks=remark, booking_number="CPB-" + rid)
        r.folio = [{"label": "Kamer - " + rate, "qty": None, "amount": 200.0}]
        r.room_names = {x: "APARTMENT" if x == "20" else "SUPERIOR DOUBLE ROOM" for x in rooms}
        if rid == "DEMO-5":
            r.folio.append({"label": "Ontbijt", "qty": 2, "amount": 40.0})
        repo.save_reservation(r)


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _params(self) -> dict:
        from urllib.parse import parse_qs, urlparse

        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _admin_api(self, method: str, path: str) -> bool:
        parts = path.strip("/").split("/")  # api monitor <hotel> <wat>
        if parts[:2] != ["api", "monitor"]:
            return False
        if method == "GET" and parts[2:] == ["hotels"]:
            self._json(200, admin.hotels())
        elif method == "GET" and len(parts) == 4 and parts[3] == "reservations":
            self._json(200, admin.list_request(parts[2], "reservations", self._params()))
        elif method == "GET" and len(parts) == 4 and parts[3] == "planboard":
            from hotel_checkin.admin import planboard

            q = self._params()
            self._json(200, planboard.view(parts[2], q.get("start", ""), int(q.get("days") or 14)))
        elif method == "GET" and len(parts) == 4 and parts[3] == "channel":
            from hotel_checkin.processes import cm_import

            self._json(200, cm_import.overview(parts[2]))
        elif method == "POST" and len(parts) == 4 and parts[3] == "planboard":
            from hotel_checkin.admin import planboard

            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                self._json(200, planboard.edit(parts[2], body, "dev"))
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
        elif method == "POST" and len(parts) == 4 and parts[3] == "preview":
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self._json(200, admin.workflow_preview(parts[2], body))
        elif method == "POST" and len(parts) == 4 and parts[3] == "dismiss":
            self._json(200, admin.dismiss_failed(parts[2], self._params().get("id", ""), "dev"))
        elif method == "POST" and len(parts) == 4 and parts[3] in ("contact", "resend", "select"):
            from urllib.parse import parse_qs, urlparse

            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if parts[3] == "select":
                self._json(200, admin.select_for_messages(parts[2], q.get("id", ""), q.get("on", "") == "1"))
            elif parts[3] == "contact":
                self._json(200, admin.add_contact(parts[2], q.get("id", ""), q.get("email", ""), q.get("phone", "")))
            else:
                self._json(200, admin.resend(parts[2], q.get("id", ""), q.get("step", ""), q.get("channel", ""),
                                             q.get("to", ""), "dev"))
        elif len(parts) == 4 and parts[3] == "settings":
            if method == "GET":
                self._json(200, admin.settings_view(parts[2]))
            elif "action=reset" in self.path:
                self._json(200, admin.settings_reset(parts[2]))
            else:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                from urllib.parse import parse_qs, urlparse
                only = [x for x in parse_qs(urlparse(self.path).query).get("only", [""])[0].split(",") if x] or None
                ok, data = admin.settings_save(parts[2], body, "dev", only)
                self._json(200 if ok else 400, data)
        elif len(parts) == 4 and parts[3] == "whatsapp":
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) if method == "POST" else b""
            status, data = admin.whatsapp(parts[2], method, self._params(), json.loads(raw) if raw else None, "dev")
            self._json(status, data)
        elif len(parts) == 4 and parts[3] == "workflow":
            if method == "GET":
                self._json(200, admin.workflow_view(parts[2]))
            elif "action=reset" in self.path:
                self._json(200, admin.workflow_reset(parts[2]))
            else:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                ok, data = admin.workflow_save(parts[2], body, "dev")
                self._json(200 if ok else 400, data)
        elif method == "POST" and len(parts) == 4 and parts[3] == "maintenance":
            from hotel_checkin.processes import maintenance

            self._json(200, maintenance.run(parts[2]))
        elif len(parts) == 4 and parts[3] == "demo":
            from hotel_checkin.processes import demo

            raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) if method == "POST" else b""
            if method == "GET":
                demo.run_due(parts[2])  # zoals de timer van de berichten in Azure
            status, data = demo.api(parts[2], method, self._params().get("action", ""), json.loads(raw) if raw else {}, "dev")
            self._json(status, data)
        elif method == "GET" and len(parts) == 4 and parts[3] == "guests":
            self._json(200, admin.list_request(parts[2], "guests", self._params()))
        elif len(parts) == 4 and parts[3] in ("lists", "list-xlsx", "list-pdf"):
            # Tabbladen Ontbijt en Kuis (zelfde als function_app.py)
            from urllib.parse import parse_qs, urlparse

            from hotel_checkin.messaging import lists
            from hotel_checkin.processes import daily_lists

            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            kind = q.get("kind", "")
            if kind not in daily_lists.KINDS:
                self._json(400, {"error": "kind"})
            elif parts[3] == "list-xlsx":
                data = admin.daily_list(parts[2], kind, q.get("day", ""))
                if data:
                    self._send(200, lists.xlsx(data, admin.hotel_name(parts[2])),
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                else:
                    self._json(404, {"error": "not_found"})
            elif parts[3] == "list-pdf":
                data = admin.daily_list(parts[2], kind, q.get("day", ""))
                if data:
                    self._send(200, lists.pdf(data, admin.hotel_name(parts[2])), "application/pdf")
                else:
                    self._json(404, {"error": "not_found"})
            elif method == "GET":
                self._json(200, daily_lists.view(parts[2], kind))
            elif q.get("action") == "send":
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                self._json(200, daily_lists.send_saved(parts[2], kind, date.fromisoformat(q.get("day", "")), by="dev",
                                                       note=str(body.get("note") or "")))
            else:
                self._json(200, {"ok": True} | daily_lists.request(parts[2], kind, date.fromisoformat(q.get("day", "")),
                                                                    by="dev", send_now=q.get("send") == "1"))
        elif method == "POST" and len(parts) == 4 and parts[3] == "guests":
            from urllib.parse import parse_qs, urlparse

            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if q.get("action") == "merge":
                self._json(200, {"ok": admin.merge_guests(parts[2], q.get("a", ""), q.get("b", ""))})
            elif q.get("action") == "invoice":
                self._json(200, admin.set_invoice_later(parts[2], q.get("a", ""), q.get("on", "") == "1"))
            else:
                self._json(200, {"ok": admin.mark_guests_different(parts[2], q.get("a", ""), q.get("b", ""))})
        elif method == "GET" and len(parts) == 4 and parts[3] == "runs":
            self._json(200, admin.runs(parts[2]) | {"can_run": True})
        elif method == "POST" and len(parts) == 4 and parts[3] == "run":
            hours = int((self.path.split("hours=") + ["48"])[1].split("&")[0] or 48)
            self._json(200, {"started": admin.start_robot(parts[2], hours)})
        elif method == "DELETE" and len(parts) == 4 and parts[3] == "runs":
            from urllib.parse import parse_qs, urlparse

            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if q.get("all") == "1":
                self._json(200, {"deleted": admin.delete_runs(parts[2], q.get("task"))})
            else:
                self._json(200, {"deleted": admin.delete_run(parts[2], q.get("id", ""))})
        else:
            self._send(404, b"Not found", "text/plain")
        return True

    def _file(self, base: Path, rel: str) -> None:
        file = base / (rel or "index.html")
        if not file.resolve().is_relative_to(base) or not file.is_file():
            return self._send(404, b"Not found", "text/plain")
        self._send(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    def do_GET(self):
        path = self.path.split("?")[0]
        if self._admin_api("GET", path):
            return None
        if path == "/monitor":
            self.send_response(302)
            self.send_header("Location", "/monitor/")
            self.end_headers()
            return None
        if path.startswith("/monitor/"):
            return self._file(ADMIN_WEB, path[len("/monitor/"):])
        if path.startswith("/api/find/"):
            from urllib.parse import parse_qs, urlparse

            from hotel_checkin.processes import find_stay

            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            return self._json(200, find_stay.page_info(path.rsplit("/", 1)[1], q.get("lang", "nl")))
        if path.startswith("/api/checkin/") and path.endswith("/doors"):
            return self._json(200, {"doors": service.door_status(path.split("/")[3]) or {}})
        if path.startswith("/api/checkin/"):
            data = service.form_data(path.rsplit("/", 1)[1], visit="v=1" in self.path)
            return self._json(200, data) if data else self._json(404, {"error": "not_found"})
        return self._file(WEB, path.lstrip("/"))

    def do_DELETE(self):
        if not self._admin_api("DELETE", self.path.split("?")[0]):
            self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        path = self.path.split("?")[0]
        if self._admin_api("POST", path):
            return None
        if path.startswith("/api/find/"):
            from hotel_checkin.processes import find_stay

            try:
                p = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                p = {}
            res = find_stay.request(path.rsplit("/", 1)[1], str(p.get("method", "")), str(p.get("value", "")),
                                    str(p.get("departure", "")), client=self.client_address[0])
            return self._json(429 if res["status"] == "limit" else 400 if res["status"] == "invalid" else 200, res)
        if not path.startswith("/api/checkin/"):
            return self._send(404, b"Not found", "text/plain")
        parts = path[len("/api/checkin/"):].split("/")
        if len(parts) == 2 and parts[1] in ("unlock", "pay"):
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                payload = {}
            if parts[1] == "pay":
                service.pay_started(parts[0])
                return self._json(200, {"ok": True})
            import time

            time.sleep(1.5)  # zoals Salto: een paar seconden
            ok, reason = service.unlock(parts[0], str((payload or {}).get("door") or ""))
            return self._json(200 if ok else 403, {"ok": ok, "reason": reason})
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "errors": {"body": "invalid"}})
        if not isinstance(payload, dict):
            return self._json(400, {"ok": False, "errors": {"body": "invalid"}})
        ok, errors = service.submit(path.rsplit("/", 1)[1], payload)
        self._json(200 if ok else 400, {"ok": ok, "errors": errors})


if __name__ == "__main__":
    if "--azure" not in sys.argv:
        repo.use_memory_store()
        seed()
    print(f"Check-in-formulier: http://localhost:{PORT}/?r=demo")
    print(f"Gast-app per fase: http://localhost:{PORT}/?r=voorbeeld-lucca.stay (ook .before .done .unpaid .code .after .rooms)")
    print(f"Gast zonder gekende contactgegevens: http://localhost:{PORT}/?r=nieuw")
    print(f"Geannuleerde reservatie: http://localhost:{PORT}/?r=annule")
    print(f"Ongeldige link: http://localhost:{PORT}/?r=fout")
    print(f"Opvolgpagina: http://localhost:{PORT}/monitor/")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
