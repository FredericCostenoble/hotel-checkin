"""Bouwblok: de Azure SQL-database, kern van de eigen Reservation Manager.

Beslist 12/12/2026: kamers, verblijven, reservaties, gasten, folio's en facturen in Azure SQL (Basic). Logboeken,
robotstatus en bewijs blijven in Table Storage.

- Aan zodra SQL_SERVER (volledige naam, bv. sql-checkin-tst-xxxx.database.windows.net) en SQL_DATABASE gezet zijn
  (infra/main.bicep zet ze voor de Function App en de robot). Anders blijft alles in Table Storage.
- Geen wachtwoorden: aanmelden met een Entra-token. SQL_CLIENT_ID = client id van de managed identity (Function
  App: id-checkin-func-<env>, robot: id-checkin-robot-<env>); zonder SQL_CLIENT_ID de gewone DefaultAzureCredential
  (bv. az login in de uitrol, voor db/migrate.py).
- Tabellen en rechten: db/migrate.py (bij elke uitrol, als beheerder).
- Tests: use_sqlite() gebruikt een sqlite-database in het geheugen met hetzelfde schema.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache

_sqlite = None  # alleen voor tests: gedeelde sqlite-verbinding


def enabled() -> bool:
    return _sqlite is not None or bool(os.environ.get("SQL_SERVER") and os.environ.get("SQL_DATABASE"))


def dialect() -> str:
    return "sqlite" if _sqlite is not None else "mssql"


def use_sqlite() -> None:
    """Tests: een lege sqlite-database in het geheugen, met het schema van migrate.py."""
    import sqlite3

    global _sqlite
    _sqlite = sqlite3.connect(":memory:", check_same_thread=False)
    from hotel_checkin.db import migrate

    migrate.apply()
    from hotel_checkin.db import tables

    tables.reset()


def use_none() -> None:
    """Tests: SQL weer uit."""
    global _sqlite
    _sqlite = None
    from hotel_checkin.db import tables

    tables.reset()


@lru_cache
def _credential():
    client_id = os.environ.get("SQL_CLIENT_ID")
    if client_id:
        from azure.identity import ManagedIdentityCredential

        return ManagedIdentityCredential(client_id=client_id)
    from hotel_checkin.core.clients import azure_credential

    return azure_credential()


def _connect():
    if _sqlite is not None:
        return _sqlite
    import mssql_python  # verbindingen worden hergebruikt (pooling staat standaard aan)

    server, database = os.environ["SQL_SERVER"], os.environ["SQL_DATABASE"]
    return mssql_python.connect(
        f"Server=tcp:{server},1433;Database={database};Encrypt=yes;TrustServerCertificate=no;"
        "Connection Timeout=30", token_provider=_credential())


@contextmanager
def cursor():
    """Een cursor in een transactie: commit als alles lukt, anders rollback."""
    conn = _connect()
    try:
        cur = conn.cursor()
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
    finally:
        if conn is not _sqlite:
            conn.close()


def table(name: str):
    """Tabel met dezelfde bewerkingen als een Table Storage-tabel (zie db/tables.py)."""
    from hotel_checkin.db import tables

    return tables.get(name)
