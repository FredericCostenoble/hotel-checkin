"""SQL-tabellen met dezelfde bewerkingen als een Table Storage-tabel (upsert_entity, get_entity, query_entities op
PartitionKey, delete_entity). Zo werkt rm/store.py ongewijzigd op beide opslagen.

- PartitionKey = [hotel_id], RowKey = [row_key]; velden met een eigen kolom (COLUMNS) staan in die kolom, de rest als
  JSON in [data].
- upsert_entity voegt samen zoals Table Storage (mode MERGE): velden die niet meegegeven worden, blijven.
- De eerste keer dat een proces een tabel gebruikt, worden de rijen uit Table Storage eenmalig overgenomen
  (tabel TableCopies houdt bij welke tabellen al overgenomen zijn).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import date, datetime

from hotel_checkin import db

# kolom -> soort (text, int, date, time); volgt het schema in db/migrate.py
COLUMNS: dict[str, dict[str, str]] = {
    "Rooms": {"unit": "text", "room": "text", "name": "text", "position": "int", "source": "text",
              "seen_at": "time"},
    "Stays": {"id": "text", "kind": "text", "reservation": "text", "unit": "text", "room": "text",
              "arrival": "date", "departure": "date", "persons": "int", "labels": "text", "guest_name": "text",
              "source": "text", "seen_at": "time"},
    "PlanboardEdits": {"id": "text", "kind": "text", "stay": "text", "reservation": "text", "mirror": "text",
                       "at": "time"},
    "ChannelBookings": {"number": "text", "arrival": "date", "departure": "date", "match": "text",
                        "seen_at": "time"},
}

_PK_FILTER = re.compile(r"^PartitionKey eq '((?:[^']|'')*)'$")
_lock = threading.Lock()
_copied: set[str] = set()


class NotFound(KeyError):
    pass


def reset() -> None:
    _copied.clear()


def get(name: str) -> SqlTable:
    if name not in COLUMNS:
        raise KeyError(f"geen SQL-tabel {name}")
    t = SqlTable(name)
    if name not in _copied:
        with _lock:
            if name not in _copied:
                copy_from_storage(name)
                _copied.add(name)
    return t


def _out(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _in(kind: str, v):
    if v is None or (v == "" and kind in ("int", "date", "time")):
        return None
    if kind == "int":
        return int(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v) if kind != "int" else v


class SqlTable:
    def __init__(self, name: str):
        self.name = name
        self.cols = COLUMNS[name]

    def _row(self, cur_desc, row) -> dict:
        names = [d[0] for d in cur_desc]
        r = dict(zip(names, row, strict=False))
        e = {"PartitionKey": r.pop("hotel_id"), "RowKey": r.pop("row_key")}
        data = r.pop("data", None)
        if data:
            e.update(json.loads(data))
        for k, v in r.items():
            if v is not None:
                e[k] = _out(v)
        return e

    def _select(self) -> str:
        cols = ", ".join(f"[{c}]" for c in ("hotel_id", "row_key", *self.cols, "data"))
        return f"SELECT {cols} FROM [{self.name}]"

    def get_entity(self, partition_key: str, row_key: str) -> dict:
        with db.cursor() as cur:
            cur.execute(f"{self._select()} WHERE [hotel_id] = ? AND [row_key] = ?", (partition_key, row_key))
            row = cur.fetchone()
            if row is None:
                raise NotFound(f"{self.name} {partition_key}/{row_key}")
            return self._row(cur.description, row)

    def query_entities(self, query_filter: str, **_kw) -> list[dict]:
        m = _PK_FILTER.match(query_filter.strip())
        if not m:
            raise ValueError(f"filter niet ondersteund: {query_filter}")
        with db.cursor() as cur:
            cur.execute(f"{self._select()} WHERE [hotel_id] = ?", (m.group(1).replace("''", "'"),))
            return [self._row(cur.description, r) for r in cur.fetchall()]

    def list_entities(self, **_kw) -> list[dict]:
        with db.cursor() as cur:
            cur.execute(self._select())
            return [self._row(cur.description, r) for r in cur.fetchall()]

    def delete_entity(self, partition_key: str, row_key: str) -> None:
        with db.cursor() as cur:
            cur.execute(f"DELETE FROM [{self.name}] WHERE [hotel_id] = ? AND [row_key] = ?", (partition_key, row_key))

    def upsert_entity(self, entity: dict, **_kw) -> None:
        pk, rk = entity["PartitionKey"], entity["RowKey"]
        fields = {k: v for k, v in entity.items() if k not in ("PartitionKey", "RowKey") and not k.startswith("_")
                  and not k.startswith("odata") and k != "Timestamp"}
        cols = {k: _in(self.cols[k], v) for k, v in fields.items() if k in self.cols}
        extra = {k: _out(v) for k, v in fields.items() if k not in self.cols}
        with db.cursor() as cur:
            if extra:  # samenvoegen met wat er al in [data] staat
                cur.execute(f"SELECT [data] FROM [{self.name}] WHERE [hotel_id] = ? AND [row_key] = ?", (pk, rk))
                row = cur.fetchone()
                if row and row[0]:
                    extra = {**json.loads(row[0]), **extra}
            values = dict(cols)
            if extra:
                values["data"] = json.dumps(extra, ensure_ascii=False)
            if values:
                sets = ", ".join(f"[{k}] = ?" for k in values)
                cur.execute(f"UPDATE [{self.name}] SET {sets} WHERE [hotel_id] = ? AND [row_key] = ?",
                            (*values.values(), pk, rk))
                if cur.rowcount and cur.rowcount > 0:
                    return
            else:
                cur.execute(f"SELECT 1 FROM [{self.name}] WHERE [hotel_id] = ? AND [row_key] = ?", (pk, rk))
                if cur.fetchone() is not None:
                    return
            names = ["hotel_id", "row_key", *values]
            cur.execute(f"INSERT INTO [{self.name}] ({', '.join(f'[{n}]' for n in names)}) "
                        f"VALUES ({', '.join('?' for _ in names)})", (pk, rk, *values.values()))


def copy_from_storage(name: str) -> int:
    """Eenmalig: alle rijen van deze tabel uit Table Storage overnemen. Geeft het aantal terug (-1 = al gedaan)."""
    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM [TableCopies] WHERE [table_name] = ?", (name,))
        if cur.fetchone() is not None:
            return -1
    from hotel_checkin.guests.repository import _table as storage_table

    try:
        rows = list(storage_table(name).list_entities())
    except Exception:  # noqa: BLE001 - geen tabel in Table Storage: niets over te nemen
        logging.info("SQL: geen rijen in Table Storage voor %s", name)
        rows = []
    t = SqlTable(name)
    for e in rows:
        t.upsert_entity(dict(e))
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM [TableCopies] WHERE [table_name] = ?", (name,))
        if cur.fetchone() is None:
            cur.execute("INSERT INTO [TableCopies] ([table_name], [copied_at], [rows]) VALUES (?, ?, ?)",
                        (name, now, len(rows)))
    logging.info("SQL: %s rijen van %s overgenomen uit Table Storage", len(rows), name)
    return len(rows)
