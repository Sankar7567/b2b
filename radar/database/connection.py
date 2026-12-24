"""SQLite connection and transaction management."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from radar.database.migrations import run_migrations


class Database:
    """Thin database adapter wrapping SQLite connections and transactions.

    All SQL lives inside `radar/database/`. Replacing SQLite with PostgreSQL
    later only requires swapping this adapter and the parameter placeholder.
    """

    placeholder = "?"

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            isolation_level=None,  # explicit BEGIN / COMMIT / ROLLBACK
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise

    def initialize(self) -> list[int]:
        """Enable WAL mode and apply pending schema migrations."""
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
        return run_migrations(self)

    def backup_to(self, destination_path: Path | str) -> Path:
        """Create a consistent SQLite backup using SQLite's online backup API."""
        dest = Path(destination_path).expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as src:
            dst = sqlite3.connect(str(dest))
            try:
                src.backup(dst)
            finally:
                dst.close()
        return dest

    def copy_file_bytes(self) -> bytes:
        """Return a consistent snapshot of the SQLite DB as bytes for download."""
        tmp = self.db_path.with_suffix(".snapshot.tmp")
        try:
            self.backup_to(tmp)
            return tmp.read_bytes()
        finally:
            if tmp.exists():
                shutil.os.unlink(tmp)
