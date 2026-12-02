"""SQLite storage for the local Jotcake library."""

from __future__ import annotations

import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('meeting', 'lecture', 'reading')),
    title TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS entries_updated_at_idx
    ON entries (updated_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_LIST_COLUMNS = "id, kind, title, tags, source_url, created_at, updated_at"


def default_db_path() -> Path:
    """Return the library path from JOTCAKE_DB, XDG_DATA_HOME, or the home directory."""
    override = os.environ.get("JOTCAKE_DB", "").strip()
    if override:
        return Path(override).expanduser()

    data_home = os.environ.get("XDG_DATA_HOME", "").strip()
    root = Path(data_home).expanduser() if data_home else Path.home() / ".local" / "share"
    return root / "jotcake" / "jotcake.sqlite3"


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with row access by column name."""
    connection = sqlite3.connect(str(path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.create_function(
        "casefold",
        1,
        lambda value: value.casefold() if value is not None else None,
    )
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(path: str | Path) -> None:
    """Create the database file and schema when missing."""
    database = Path(path)
    existed = database.exists()
    database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = connect(database)
    try:
        connection.executescript(SCHEMA)
        connection.commit()
    finally:
        connection.close()
    if not existed:
        try:
            database.chmod(0o600)
        except OSError:
            pass


def init_app(app) -> None:
    """Wire the database into a Flask app and create the schema."""
    database = Path(str(app.config["DATABASE"])).expanduser()
    app.config["DATABASE"] = str(database)
    init_db(database)
    app.teardown_appcontext(close_db)


def get_or_create_secret(path: str | Path) -> str:
    """Return a stable local session secret, creating one on first use.

    Keeping the secret in the database lets an open form keep its CSRF token
    after the server restarts. The database is already the private local store.
    """
    if str(path) == ":memory:":
        return secrets.token_hex(32)

    connection = connect(path)
    try:
        row = connection.execute(
            "SELECT value FROM settings WHERE key = 'session_secret'"
        ).fetchone()
        if row is not None and row["value"]:
            return str(row["value"])

        candidate = secrets.token_hex(32)
        connection.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('session_secret', ?)",
            (candidate,),
        )
        connection.commit()
        row = connection.execute(
            "SELECT value FROM settings WHERE key = 'session_secret'"
        ).fetchone()
        if row is not None and row["value"]:
            return str(row["value"])
        return candidate
    except sqlite3.Error:
        return secrets.token_hex(32)
    finally:
        connection.close()


def get_db() -> sqlite3.Connection:
    """Return the request-scoped connection, opening it on first use."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def escape_like(value: str) -> str:
    """Escape LIKE metacharacters so searches are literal."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def create_entry(
    connection: sqlite3.Connection,
    *,
    kind: str,
    title: str,
    tags: str,
    source_url: str,
    source_text: str,
    notes: str,
) -> int:
    now = utc_now()
    cursor = connection.execute(
        """
        INSERT INTO entries
            (kind, title, tags, source_url, source_text, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (kind, title, tags, source_url, source_text, notes, now, now),
    )
    connection.commit()
    return int(cursor.lastrowid)


def get_entry(connection: sqlite3.Connection, entry_id: int) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM entries WHERE id = ?",
        (entry_id,),
    ).fetchone()


def list_entries(connection: sqlite3.Connection, query: str = "") -> list[sqlite3.Row]:
    """List entries newest first, optionally by literal substring match."""
    if query:
        pattern = f"%{escape_like(query.casefold())}%"
        return connection.execute(
            f"""
            SELECT {_LIST_COLUMNS}
            FROM entries
            WHERE casefold(title) LIKE ? ESCAPE '\\'
               OR casefold(tags) LIKE ? ESCAPE '\\'
               OR casefold(source_text) LIKE ? ESCAPE '\\'
               OR casefold(notes) LIKE ? ESCAPE '\\'
            ORDER BY updated_at DESC, id DESC
            """,
            (pattern, pattern, pattern, pattern),
        ).fetchall()

    return connection.execute(
        f"SELECT {_LIST_COLUMNS} FROM entries ORDER BY updated_at DESC, id DESC"
    ).fetchall()


def update_entry(
    connection: sqlite3.Connection,
    entry_id: int,
    *,
    title: str,
    tags: str,
    source_url: str,
    notes: str,
) -> bool:
    cursor = connection.execute(
        """
        UPDATE entries
        SET title = ?, tags = ?, source_url = ?, notes = ?, updated_at = ?
        WHERE id = ?
        """,
        (title, tags, source_url, notes, utc_now(), entry_id),
    )
    connection.commit()
    return cursor.rowcount == 1
