"""Pagina's rond de Channel Manager omzetten naar gegevens. Alleen tekst omzetten: geen browser, geen beslissingen.

Koppeling (Instellingen > Distributie in de Reservation Manager, /Customer/Settings/Cubilis), vier tabellen
table.tblConnections:
1. tblRoomRateConnections "Reserveringen": kamertypes en tarieven van de Reservation Manager.
   tr.configRoom data-id=<kamertype RM> data-partnerid=<kamertype CM> (leeg = niet gekoppeld)
   tr.configRate data-unittypeid=<kamertype RM> data-rateid=<tarief RM> data-partnerid=<tarief CM><kamertype CM>
2. tblRoomRateConnections "Distributie": kamertypes en tarieven van de Channel Manager.
   tr.configRoom data-partnerroomid=<kamertype CM>
   tr.configRate data-partnerratepartnerroomid=<kamertype CM> data-partnerratepartnerrateid=<tarief CM> (0 = standaardtarief)
3. tblExtraConnections "Reserveringen": extra's van de RM (groepen als configRoom), tr.extraConfig data-id, data-partnerid
4. tblExtraConnections "Distributie": extra's van de CM, tr.configExtra data-partnerextraid
Gekoppeld: in de laatste cel een div met klasse configConnected (niet gekoppeld: configNotConnected).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo


@dataclass
class CmRatePlan:
    id: str  # tarief in de Channel Manager (0 = standaardtarief van het kamertype)
    room_type_id: str  # kamertype in de Channel Manager
    name: str
    rm_rate_ids: list[str] = field(default_factory=list)  # gekoppelde tarieven in de Reservation Manager


@dataclass
class CmRoomType:
    id: str  # kamertype in de Channel Manager
    name: str
    rm_unit_type_id: str | None = None  # gekoppeld kamertype in de Reservation Manager
    rate_plans: list[CmRatePlan] = field(default_factory=list)


@dataclass
class RmRate:
    id: str  # tarief in de Reservation Manager
    unit_type_id: str
    name: str
    connected: bool
    cm_rate_id: str | None = None
    cm_room_type_id: str | None = None


@dataclass
class CmExtra:
    id: str  # extra in de Channel Manager
    name: str
    rm_extra_ids: list[str] = field(default_factory=list)


@dataclass
class Distribution:
    """Koppeling tussen Reservation Manager en Channel Manager."""
    room_types: list[CmRoomType] = field(default_factory=list)
    rm_unit_types: dict[str, str] = field(default_factory=dict)  # kamertype RM -> naam
    rm_rates: list[RmRate] = field(default_factory=list)
    extras: list[CmExtra] = field(default_factory=list)
    rm_extras: dict[str, str] = field(default_factory=dict)  # extra RM -> naam

    def room_type(self, cm_id: str) -> CmRoomType | None:
        return next((r for r in self.room_types if r.id == str(cm_id)), None)

    def rm_rate_for(self, cm_room_type_id: str, cm_rate_id: str) -> list[RmRate]:
        """De tarieven van de Reservation Manager die op dit tarief van de Channel Manager gekoppeld zijn."""
        return [r for r in self.rm_rates if r.connected and r.cm_room_type_id == str(cm_room_type_id)
                and r.cm_rate_id == str(cm_rate_id)]


class _Rows(HTMLParser):
    """Rijen van de tabellen tblConnections: per tabel (klasse, kop) de rijen met attributen, celteksten en koppelstatus."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[dict] = []
        self._row: dict | None = None
        self._cell: list[str] | None = None
        self._in_head = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "table" and "tblConnections" in a.get("class", ""):
            self.tables.append({"cls": a["class"], "head": "", "rows": []})
        elif not self.tables:
            return
        elif tag == "thead":
            self._in_head = True
        elif tag == "tr" and not self._in_head:
            self._row = {"attrs": a, "cells": [], "connected": None}
        elif tag == "td":
            self._cell = []
        elif tag == "div" and self._row is not None:
            cls = a.get("class", "").split()
            if "configConnected" in cls:
                self._row["connected"] = True
            elif "configNotConnected" in cls:
                self._row["connected"] = False

    def handle_endtag(self, tag):
        if not self.tables:
            return
        if tag == "thead":
            self._in_head = False
        elif tag == "td" and self._cell is not None:
            text = " ".join("".join(self._cell).split())
            if self._in_head:
                self.tables[-1]["head"] = self.tables[-1]["head"] or text
            elif self._row is not None:
                self._row["cells"].append(text)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[-1]["rows"].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _name(row: dict) -> str:
    return row["cells"][1] if len(row["cells"]) > 1 else ""


def _split_partner_rate(partner: str, cm_room_type_id: str | None) -> tuple[str | None, str | None]:
    """data-partnerid van een RM-tarief = <tarief CM><kamertype CM>, bv. 13332255497 = 133322 + 55497."""
    if not partner:
        return None, None
    if cm_room_type_id and partner.endswith(cm_room_type_id) and len(partner) > len(cm_room_type_id):
        return partner[: -len(cm_room_type_id)], cm_room_type_id
    return partner, cm_room_type_id


def parse_distribution(html: str) -> Distribution:
    """Instellingen > Distributie (/Customer/Settings/Cubilis) naar een Distribution."""
    p = _Rows()
    p.feed(html)
    out = Distribution()
    room_rate = [t for t in p.tables if "tblRoomRateConnections" in t["cls"]]
    extra = [t for t in p.tables if "tblExtraConnections" in t["cls"]]

    # Kant van de Channel Manager (rijen met data-partnerroomid)
    rm_rooms: dict[str, str] = {}  # kamertype RM -> kamertype CM
    rm_room_partner: dict[str, str] = {}
    for t in room_rate:
        for row in t["rows"]:
            a = row["attrs"]
            cls = a.get("class", "")
            if "data-partnerroomid" in a and "configRoom" in cls:
                out.room_types.append(CmRoomType(id=a["data-partnerroomid"], name=_name(row)))
            elif "data-partnerratepartnerroomid" in a:
                room = out.room_type(a["data-partnerratepartnerroomid"])
                plan = CmRatePlan(id=a.get("data-partnerratepartnerrateid", ""), room_type_id=a["data-partnerratepartnerroomid"],
                                  name=_name(row))
                if room:
                    room.rate_plans.append(plan)
            elif "configRoom" in cls and "data-id" in a:  # kamertype van de RM
                out.rm_unit_types[a["data-id"]] = _name(row)
                rm_room_partner[a["data-id"]] = a.get("data-partnerid", "")
                if a.get("data-partnerid") and row["connected"]:
                    rm_rooms[a["data-id"]] = a["data-partnerid"]
            elif "configRate" in cls and "data-rateid" in a:  # tarief van de RM
                unit = a.get("data-unittypeid", "")
                cm_rate, cm_room = _split_partner_rate(a.get("data-partnerid", ""), rm_room_partner.get(unit))
                out.rm_rates.append(RmRate(id=a["data-rateid"], unit_type_id=unit, name=_name(row),
                                           connected=bool(row["connected"]) and bool(cm_rate is not None),
                                           cm_rate_id=cm_rate, cm_room_type_id=cm_room))
    for rm_id, cm_id in rm_rooms.items():
        room = out.room_type(cm_id)
        if room:
            room.rm_unit_type_id = rm_id
    for rate in out.rm_rates:
        room = out.room_type(rate.cm_room_type_id or "")
        plan = next((x for x in room.rate_plans if x.id == rate.cm_rate_id), None) if room else None
        if plan and rate.connected:
            plan.rm_rate_ids.append(rate.id)

    # Extra's
    for t in extra:
        for row in t["rows"]:
            a = row["attrs"]
            if "data-partnerextraid" in a:
                out.extras.append(CmExtra(id=a["data-partnerextraid"], name=_name(row)))
            elif "extraConfig" in a.get("class", "") and "data-id" in a:
                out.rm_extras[a["data-id"]] = _name(row)
                if a.get("data-partnerid") and row["connected"]:
                    cm = next((x for x in out.extras if x.id == a["data-partnerid"]), None)
                    if cm is None:
                        cm = CmExtra(id=a["data-partnerid"], name="")
                        out.extras.append(cm)
                    cm.rm_extra_ids.append(a["data-id"])
    # Namen van CM-extra's die eerst als koppeling gezien werden, aanvullen
    by_id: dict[str, CmExtra] = {}
    for x in out.extras:
        if x.id in by_id:
            by_id[x.id].name = by_id[x.id].name or x.name
            by_id[x.id].rm_extra_ids += [i for i in x.rm_extra_ids if i not in by_id[x.id].rm_extra_ids]
        else:
            by_id[x.id] = x
    out.extras = list(by_id.values())
    return out



# ---------------------------------------------------------------------------------------------------------------
# API van de Channel Manager (JSON), verkenning 12/12/2026
#
# GET /api/Reservations/search?query=&viewState=-1&reservationStateFilter=0&dateRangeFilter=0&sortBy=0
#     &sortDirection=0&take=25&pageIndex=0
#   reservationStateFilter: 0 alle, 1 actieve, 2 geannuleerde. Standaard nieuwste boeking eerst.
#   {"pageIndex", "totalPages", "totalResults", "items": [{"id": 62504449, "status": "new" | "modified",
#     "creationDate": "2026-12-11T20:56:49" (lokale tijd), "arrivalDate": "2027-04-27T00:00:00", "departureDate",
#     "totalAmount": 351.87, "guestName", "occupancy": 2, "nights": 4, "channelName": "Booking.com",
#     "state": 1 (3 = geannuleerd), "externalIdentifier": "5654699248", "confirmed": false}]}
# GET /api/Availability/master/{start}/{end}
#   {"dates": [{"date": "2026-12-12T00:00:00", "availability": 5, "isClosed": false,
#     "accommodationTypes": [{"id", "name", "availability", "isClosed"}]}]}
# GET /api/Availability/v2/{start}/{end}/channel/{channelId}
#   {"channelId", "supportedFunctionalities": {...}, "accommodationTypes": [{"id", "rateId", "dates": [{"date":
#     "2026-12-12", "availability", "price", "singleUsePrice", "minStay", "maxStay", "minStayOnArrival",
#     "maxStayOnArrival", "isClosed", "canCheckin", "canCheckout"}]}]}
# GET /api/Availability/state: kanalen met hun kamertypes en tarieven
#   {"channels": [{"id", "name", "isEnabled", "accommodationTypes": [{"id", "name"}], "rates": [{"id", "name",
#     "rateGroupId", "accommodationTypes": [...]}]}], "groups": [{"id", "name", "channels": [...]}]}
# ---------------------------------------------------------------------------------------------------------------

TZ = ZoneInfo("Europe/Brussels")
CANCELLED_STATE = 3


def _day(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def _local(value: str | None) -> datetime | None:
    """Tijd van de Channel Manager (zonder tijdzone, lokale tijd van het hotel)."""
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


@dataclass
class ReservationRow:
    """Eén regel uit de reservatielijst van de Channel Manager."""
    number: str  # nummer in de Channel Manager (ook in de meldingsmail van Cubilis)
    status: str  # new, modified, cancelled
    channel: str | None
    channel_reference: str | None
    booked_at: datetime | None
    arrival: date | None
    departure: date | None
    guest_name: str
    guests: int | None
    nights: int | None
    total: float | None


def parse_reservation_rows(body: dict) -> list[ReservationRow]:
    out = []
    for it in body.get("items") or []:
        state = it.get("state")
        status = "cancelled" if state == CANCELLED_STATE else (it.get("status") or "").lower() or "new"
        out.append(ReservationRow(
            number=str(it.get("id")), status=status, channel=it.get("channelName") or None,
            channel_reference=it.get("externalIdentifier") or None, booked_at=_local(it.get("creationDate")),
            arrival=_day(it.get("arrivalDate")), departure=_day(it.get("departureDate")),
            guest_name=(it.get("guestName") or "").strip(), guests=it.get("occupancy"), nights=it.get("nights"),
            total=it.get("totalAmount")))
    return out


@dataclass
class ChannelInfo:
    id: str
    name: str
    enabled: bool
    room_types: dict[str, str] = field(default_factory=dict)  # kamertype CM -> naam
    rates: dict[str, str] = field(default_factory=dict)  # tarief CM -> naam


def parse_channels(body: dict) -> list[ChannelInfo]:
    """Kanalen uit /api/Availability/state (ook die in een groep zitten)."""
    seen: dict[str, ChannelInfo] = {}
    channels = list(body.get("channels") or [])
    for g in body.get("groups") or []:
        channels += g.get("channels") or []
    for ch in channels:
        cid = str(ch.get("id"))
        if cid in seen:
            continue
        seen[cid] = ChannelInfo(
            id=cid, name=ch.get("name") or "", enabled=bool(ch.get("isEnabled")),
            room_types={str(a["id"]): a.get("name") or "" for a in ch.get("accommodationTypes") or [] if "id" in a},
            rates={str(r["id"]): r.get("name") or "" for r in ch.get("rates") or [] if "id" in r})
    return list(seen.values())


def parse_master_availability(body: dict) -> list[dict]:
    """Beschikbaarheid per dag en kamertype (alle kanalen samen): dicts met day, room_type_id, name, available,
    closed."""
    out = []
    for d in body.get("dates") or []:
        day = _day(d.get("date"))
        for a in d.get("accommodationTypes") or []:
            out.append({"day": day, "room_type_id": str(a.get("id")), "name": a.get("name") or "",
                        "available": a.get("availability"), "closed": a.get("isClosed")})
    return out


def parse_channel_availability(body: dict) -> list[dict]:
    """Per kamertype, tarief en dag voor één kanaal: beschikbaarheid, prijs en restricties."""
    out = []
    for a in body.get("accommodationTypes") or []:
        for d in a.get("dates") or []:
            out.append({
                "day": _day(d.get("date")), "room_type_id": str(a.get("id")),
                "rate_plan_id": None if a.get("rateId") is None else str(a.get("rateId")),
                "available": d.get("availability"), "price": d.get("price"),
                "single_use_price": d.get("singleUsePrice"),
                "min_stay": d.get("minStay"), "max_stay": d.get("maxStay"),
                "min_stay_arrival": d.get("minStayOnArrival"), "max_stay_arrival": d.get("maxStayOnArrival"),
                "closed": d.get("isClosed"),
                "closed_to_arrival": None if d.get("canCheckin") is None else not d.get("canCheckin"),
                "closed_to_departure": None if d.get("canCheckout") is None else not d.get("canCheckout"),
            })
    return out


# ---------------------------------------------------------------------------------------------------------------
# Detail van een reservatie: printpagina /Customer/Reservations/Print/{nummer} (HTML), verkenning 12/12/2026.
# Blokken (div.onderdeeltitle): Algemene informatie (Naam:, E-mailadres:, Adres:), Aankomst en vertrek (ID: <nummer>
# (<nummer kanaal>), Via:, Aankomstdatum:, Vertrekdatum:, Status:, Aankomstuur:), tabel.overview (Accommodatie type |
# Volwassene | Kind | Baby | Prijzen, daarna Totaalprijs), Accommodatie type details (per kamer: "Rate for
# 14-12-2026: 123,45 EUR (tarief)" of "Price for 2026-12-14: EUR 123,45 (tarief)", "Guest name: ..."), en een laatste
# blok met opmerkingen en betaalinfo van het kanaal.
# ---------------------------------------------------------------------------------------------------------------

_NIGHT = re.compile(
    r"(?:Rate|Price|Prijs)\s+(?:for|voor)\s+(\d{1,2}-\d{1,2}-\d{4}|\d{4}-\d{2}-\d{2})\s*:\s*"
    r"(?:([A-Z]{3})\s*)?([\d.]+,\d{2}|\d+(?:\.\d{1,2})?)\s*(?:([A-Z]{3}))?\s*(?:\((.*?)\)?\s*)?$", re.IGNORECASE)
_VCC = re.compile(r"virtual\s*(credit\s*)?card|\bvcc\b|virtuele\s*kaart|pre-?paid|paid[_ ]by", re.IGNORECASE)


def _amount(text: str) -> float:
    t = text.strip()
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    return float(t)


def _night_day(text: str) -> date:
    if re.match(r"\d{4}-", text):
        return date.fromisoformat(text)
    d, m, y = (int(x) for x in text.split("-"))
    return date(y, m, d)


class _Print(HTMLParser):
    """Tekstregels per blok (div.onderdeeltitle) en de rijen van tabel.overview."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sections: dict[str, list[str]] = {}
        self.overview: list[list[str]] = []
        self.title = ""
        self._section = ""
        self._in_title = False
        self._in_doc_title = False
        self._buf: list[str] = []
        self._overview_depth = 0
        self._cells: list[str] | None = None
        self._cell: list[str] | None = None

    def _flush(self):
        text = " ".join("".join(self._buf).split())
        if text and self._section:
            self.sections.setdefault(self._section, []).append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self._in_doc_title = True
        if tag == "div" and "onderdeeltitle" in a.get("class", ""):
            self._flush()
            self._in_title = True
            self._section = ""
            return
        if tag == "table" and "overview" in a.get("class", ""):
            self._overview_depth = 1
        elif tag == "table" and self._overview_depth:
            self._overview_depth += 1
        if self._overview_depth and tag == "tr":
            self._cells = []
        if self._overview_depth and tag == "td":
            self._cell = []
        if tag in ("br", "tr", "td", "span", "p"):
            self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_doc_title = False
        if tag == "div" and self._in_title:
            self._in_title = False
            self._section = " ".join("".join(self._buf).split())
            self._buf = []
            return
        if self._overview_depth and tag == "td" and self._cell is not None and self._cells is not None:
            self._cells.append(" ".join("".join(self._cell).split()))
            self._cell = None
        if self._overview_depth and tag == "tr" and self._cells is not None:
            self.overview.append(self._cells)
            self._cells = None
        if tag == "table" and self._overview_depth:
            self._overview_depth -= 1
        if tag in ("td", "tr", "span", "p", "table", "div"):
            self._flush()

    def handle_data(self, data):
        if self._in_doc_title:
            self.title += data
            return
        self._buf.append(data)
        if self._cell is not None:
            self._cell.append(data)


def _field(lines: list[str], *labels: str) -> str | None:
    for line in lines:
        for label in labels:
            if line.lower().startswith(label.lower() + ":"):
                value = line[len(label) + 1:].strip()
                return value or None
    return None


def _first_section(p: _Print, *names: str) -> list[str]:
    for key, lines in p.sections.items():
        if any(key.lower().startswith(n.lower()) for n in names):
            return lines
    return []


@dataclass
class PrintedRoom:
    room_type: str  # naam van het kamertype zoals op de pagina
    adults: int | None = None
    children: int | None = None
    babies: int | None = None
    total: float | None = None
    rate_plan: str | None = None  # naam van het tarief (uit de prijs per nacht)
    price_per_night: dict[date, float] = field(default_factory=dict)
    guest_name: str | None = None


@dataclass
class PrintedReservation:
    number: str | None
    channel_reference: str | None
    channel: str | None
    status: str | None
    arrival: date | None
    departure: date | None
    arrival_time: str | None
    guest_name: str | None
    email: str | None
    address: str | None
    rooms: list[PrintedRoom] = field(default_factory=list)
    total: float | None = None
    currency: str | None = None
    remarks: str | None = None  # laatste blok: opmerkingen en betaalinfo van het kanaal
    virtual_card: bool | None = None


def parse_print(html: str) -> PrintedReservation:
    from hotel_checkin.pms.lighthouse_parse import parse_date

    p = _Print()
    p.feed(html)
    p._flush()
    general = _first_section(p, "Algemene informatie", "General information")
    stay = _first_section(p, "Aankomst en vertrek", "Arrival and departure")
    ident = _field(stay, "ID") or ""
    m = re.match(r"\s*(\d+)\s*(?:\((.*?)\))?", ident)

    def day(label_nl: str, label_en: str) -> date | None:
        v = _field(stay, label_nl, label_en)
        try:
            return parse_date(v) if v else None
        except ValueError:
            return None

    out = PrintedReservation(
        number=m.group(1) if m else None, channel_reference=(m.group(2) or None) if m else None,
        channel=_field(stay, "Via"), status=_field(stay, "Status"),
        arrival=day("Aankomstdatum", "Arrival date"), departure=day("Vertrekdatum", "Departure date"),
        arrival_time=_field(stay, "Aankomstuur", "Arrival time"),
        guest_name=_field(general, "Naam", "Name"), email=_field(general, "E-mailadres", "E-mail"),
        address=_field(general, "Adres", "Address"),
    )
    # tabel.overview: kop, kamers, totaal
    for row in p.overview[1:]:
        cells = [c for c in row if c != ""]
        if not cells:
            continue
        money = re.search(r"([\d.]+,\d{2}|\d+\.\d{2})\s*([A-Z]{3})?", cells[-1])
        if len(row) >= 5 and money and not re.match(r"Totaal|Total", cells[0], re.IGNORECASE):
            nums = [int(c) if c.isdigit() else None for c in row[1:4]]
            out.rooms.append(PrintedRoom(room_type=row[0], adults=nums[0], children=nums[1], babies=nums[2],
                                         total=_amount(money.group(1))))
            out.currency = out.currency or money.group(2)
        elif money and any(re.match(r"Totaal|Total", c, re.IGNORECASE) for c in cells):
            out.total = _amount(money.group(1))
            out.currency = out.currency or money.group(2)
    # Accommodatie type details: per kamer de prijs per nacht en de naam van de gast
    details = _first_section(p, "Accommodatie type details", "Accommodation type details")
    room: PrintedRoom | None = None
    rooms_by_name = {r.room_type: r for r in out.rooms}
    for line in details:
        if line in ("Accommodatie type", "Accommodation type", "Extra information", "Extra informatie"):
            continue
        if line in rooms_by_name:
            room = rooms_by_name[line]
            continue
        n = _NIGHT.search(line)
        if n:
            if room is None:
                room = out.rooms[0] if out.rooms else None
            if room is not None:
                room.price_per_night.setdefault(_night_day(n.group(1)), _amount(n.group(3)))
                rate = (n.group(5) or "").strip()
                if rate.count("(") > rate.count(")"):  # "(Standard rate (Standard Rate)": laatste haakje weer erbij
                    rate += ")"
                room.rate_plan = room.rate_plan or rate or None
            continue
        g = re.match(r"(?:Guest name|Naam gast|Naam)\s*:\s*(.+)", line, re.IGNORECASE)
        if g and room is not None and not room.guest_name:
            room.guest_name = g.group(1).strip()
    remarks = _first_section(p, "Opmerkingen", "Remarks")
    out.remarks = "\n".join(remarks) or None
    out.virtual_card = bool(_VCC.search(out.remarks or "")) if out.remarks is not None else None
    return out
