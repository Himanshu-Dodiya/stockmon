"""SQLite access and a tiny file-based migration runner.

Design choices worth noting:

* We open a fresh short-lived connection per unit of work via ``get_conn()``.
  SQLite connections are cheap to open and are NOT safe to share across threads.
  Because the collector runs in a worker thread (via asyncio.to_thread) while the
  bot runs on the event loop, opening per-call sidesteps every thread-safety
  problem with zero locking. At 1-5 users this overhead is irrelevant.

* ``PRAGMA journal_mode=WAL`` lets readers and the writer coexist without
  blocking, and ``foreign_keys=ON`` enforces the cascades in the schema.

* Migrations are plain .sql files in the migrations/ directory, applied in
  filename order and recorded in schema_version. No ORM, no Alembic — you can
  read exactly what the database looks like by reading the .sql files.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


@contextmanager
def get_conn(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a configured connection inside a transaction context."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_version_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            filename   TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )


def migrate(db_path: Path) -> None:
    """Apply any migration files that have not yet been recorded."""
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    with get_conn(db_path) as conn:
        _ensure_version_table(conn)
        applied = {
            row["filename"]
            for row in conn.execute("SELECT filename FROM schema_version")
        }
        for path in files:
            if path.name in applied:
                continue
            logger.info("Applying migration %s", path.name)
            sql = path.read_text(encoding="utf-8")
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_version (filename) VALUES (?)", (path.name,)
            )
    logger.info("Database is up to date (%d migration file(s)).", len(files))
