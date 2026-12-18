from __future__ import annotations

from pathlib import Path
from sqlite3 import Connection

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.pool import NullPool


def create_livetalk_engine(path: str | Path, *, read_only: bool = False) -> Engine:
    """Open an existing LiveTalk SQLite file without creating or migrating it.

    Use the returned engine with ``sqlalchemy.orm.Session`` and the models in
    ``apps.api.database.livetalk.models``. File fields are stored paths, relative to
    LiveTalk's media root when using its local file storage.
    """
    database = Path(path).expanduser().resolve(strict=True)
    url = URL.create(
        "sqlite+pysqlite",
        database=database.as_uri(),
        query={"uri": "true", "mode": "ro" if read_only else "rw"},
    )
    # Open a fresh connection for read-only snapshots that may be replaced on disk.
    engine = create_engine(url, poolclass=NullPool if read_only else None)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: Connection, _connection_record: object) -> None:
        connection.execute("PRAGMA foreign_keys = ON").close()

    return engine
