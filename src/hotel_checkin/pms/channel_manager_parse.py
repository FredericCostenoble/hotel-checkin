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

from dataclasses import dataclass, field
from html.parser import HTMLParser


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

