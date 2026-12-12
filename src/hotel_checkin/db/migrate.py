"""Schema van de Azure SQL-database en rechten van de apps. Draait bij elke uitrol (deploy.yml) als beheerder:

    python -m hotel_checkin.db.migrate --grant id-checkin-func-tst=<client id> --grant id-checkin-robot-tst=<client id>

Elke versie draait één keer (tabel SchemaVersion). Een bestaande versie nooit aanpassen: een wijziging is een
nieuwe versie achteraan. Identifiers altijd tussen [ ] (werkt in SQL Server en in sqlite voor de tests).
De apps krijgen alleen lezen en schrijven (db_datareader, db_datawriter), geen schemawijzigingen.
"""

from __future__ import annotations

import argparse
import re

from hotel_checkin import db

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (1, "planbord: kamers, verblijven, wijzigingen, Channel Manager-boekingen", [
        """CREATE TABLE [Rooms] (
            [hotel_id] NVARCHAR(50) NOT NULL, [row_key] NVARCHAR(200) NOT NULL,
            [unit] NVARCHAR(100), [room] NVARCHAR(20), [name] NVARCHAR(200), [position] INT,
            [source] NVARCHAR(30), [seen_at] DATETIMEOFFSET, [data] NVARCHAR(MAX),
            CONSTRAINT [PK_Rooms] PRIMARY KEY ([hotel_id], [row_key]))""",
        """CREATE TABLE [Stays] (
            [hotel_id] NVARCHAR(50) NOT NULL, [row_key] NVARCHAR(200) NOT NULL,
            [id] NVARCHAR(150), [kind] NVARCHAR(20), [reservation] NVARCHAR(50), [unit] NVARCHAR(100),
            [room] NVARCHAR(20), [arrival] DATE, [departure] DATE, [persons] INT, [labels] NVARCHAR(MAX),
            [guest_name] NVARCHAR(200), [source] NVARCHAR(30), [seen_at] DATETIMEOFFSET, [data] NVARCHAR(MAX),
            CONSTRAINT [PK_Stays] PRIMARY KEY ([hotel_id], [row_key]))""",
        "CREATE INDEX [IX_Stays_departure] ON [Stays] ([hotel_id], [departure])",
        "CREATE INDEX [IX_Stays_reservation] ON [Stays] ([hotel_id], [reservation])",
        """CREATE TABLE [PlanboardEdits] (
            [hotel_id] NVARCHAR(50) NOT NULL, [row_key] NVARCHAR(200) NOT NULL,
            [id] NVARCHAR(100), [kind] NVARCHAR(30), [stay] NVARCHAR(150), [reservation] NVARCHAR(50),
            [mirror] NVARCHAR(20), [at] DATETIMEOFFSET, [data] NVARCHAR(MAX),
            CONSTRAINT [PK_PlanboardEdits] PRIMARY KEY ([hotel_id], [row_key]))""",
        """CREATE TABLE [ChannelBookings] (
            [hotel_id] NVARCHAR(50) NOT NULL, [row_key] NVARCHAR(200) NOT NULL,
            [number] NVARCHAR(30), [arrival] DATE, [departure] DATE, [match] NVARCHAR(50),
            [seen_at] DATETIMEOFFSET, [data] NVARCHAR(MAX),
            CONSTRAINT [PK_ChannelBookings] PRIMARY KEY ([hotel_id], [row_key]))""",
        """CREATE TABLE [TableCopies] (
            [table_name] NVARCHAR(100) NOT NULL, [copied_at] DATETIMEOFFSET, [rows] INT,
            CONSTRAINT [PK_TableCopies] PRIMARY KEY ([table_name]))""",
    ]),
]

_VERSION_TABLE = """CREATE TABLE [SchemaVersion] ([version] INT NOT NULL, [note] NVARCHAR(200),
    [applied_at] DATETIMEOFFSET, CONSTRAINT [PK_SchemaVersion] PRIMARY KEY ([version]))"""


def _sqlite(sql: str) -> str:
    sql = re.sub(r"NVARCHAR\((\d+|MAX)\)", "TEXT", sql)
    sql = re.sub(r"\bDATETIMEOFFSET\b", "TEXT", sql)
    sql = re.sub(r"\bDATE\b", "TEXT", sql)
    return re.sub(r"\bINT\b", "INTEGER", sql)


def _exec(cur, sql: str, params: tuple = ()) -> None:
    cur.execute(_sqlite(sql) if db.dialect() == "sqlite" else sql, params)


def _has_version_table(cur) -> bool:
    if db.dialect() == "sqlite":
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='SchemaVersion'")
    else:
        cur.execute("SELECT name FROM sys.tables WHERE name = 'SchemaVersion'")
    return cur.fetchone() is not None


def _now_sql() -> str:
    return "datetime('now')" if db.dialect() == "sqlite" else "SYSDATETIMEOFFSET()"


def apply() -> list[int]:
    """Ontbrekende versies uitvoeren. Geeft de nieuw uitgevoerde versies terug."""
    with db.cursor() as cur:
        if not _has_version_table(cur):
            _exec(cur, _VERSION_TABLE)
        cur.execute("SELECT [version] FROM [SchemaVersion]")
        done = {int(r[0]) for r in cur.fetchall()}
    new = []
    for version, note, statements in MIGRATIONS:
        if version in done:
            continue
        with db.cursor() as cur:  # elke versie in één transactie
            for sql in statements:
                _exec(cur, sql)
            cur.execute(f"INSERT INTO [SchemaVersion] ([version], [note], [applied_at]) VALUES (?, ?, {_now_sql()})",
                        (version, note))
        new.append(version)
    return new


_NAME = re.compile(r"^[A-Za-z0-9-]{1,100}$")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def grant(name: str, client_id: str) -> None:
    """Databasegebruiker voor een managed identity (op client id, zonder Entra-directory op te zoeken), met
    lezen en schrijven."""
    if not _NAME.match(name) or not _GUID.match(client_id):
        raise ValueError(f"ongeldige naam of client id: {name}")
    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM sys.database_principals WHERE name = ?", (name,))
        if cur.fetchone() is None:
            cur.execute(f"CREATE USER [{name}] WITH SID = "
                        f"{_sid(client_id)}, TYPE = E")
        for role in ("db_datareader", "db_datawriter"):
            cur.execute(f"ALTER ROLE [{role}] ADD MEMBER [{name}]")


def _sid(client_id: str) -> str:
    """SID van een Entra-applicatie = de client id als 16 bytes (zoals CONVERT(varbinary(16), uniqueidentifier))."""
    import uuid

    return "0x" + uuid.UUID(client_id).bytes_le.hex().upper()


def main() -> None:
    p = argparse.ArgumentParser(description="Schema en rechten van de database")
    p.add_argument("--grant", action="append", default=[], help="naam=client id van een managed identity")
    args = p.parse_args()
    new = apply()
    print(f"Schema: nieuwe versies {new or 'geen'}")
    for g in args.grant:
        name, _, cid = g.partition("=")
        if name and cid:
            grant(name, cid)
            print(f"Rechten: {name}")


if __name__ == "__main__":
    main()
