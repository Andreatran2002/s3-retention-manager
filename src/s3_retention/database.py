"""Database connection and schema management for S3 Retention Manager.

Provides a lightweight wrapper around sqlite3 with schema initialization
and context manager support.
"""

import os
import sqlite3
from typing import Any, Optional

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS retention_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_name TEXT NOT NULL,
    bucket TEXT NOT NULL,
    prefix TEXT NOT NULL,
    retention_days INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(bucket, prefix)
);

CREATE TABLE IF NOT EXISTS execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL,
    worker_id TEXT NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    objects_scanned INTEGER DEFAULT 0,
    objects_deleted INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    error_message TEXT,
    FOREIGN KEY (rule_id) REFERENCES retention_rules(id)
);

CREATE TABLE IF NOT EXISTS active_workers (
    worker_id TEXT PRIMARY KEY,
    pid INTEGER NOT NULL,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


class Database:
    """SQLite database wrapper with schema management.

    Usage::

        with Database("./data/retention.db") as db:
            db.init_schema()
            cursor = db.execute("SELECT * FROM retention_rules")
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> None:
        """Open a connection to the SQLite database.

        Creates parent directories and the database file if they don't exist.
        Safe to call multiple times (idempotent).
        """
        if self._conn is not None:
            return

        # Ensure parent directory exists
        parent_dir = os.path.dirname(self.db_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.row_factory = sqlite3.Row

    def close(self) -> None:
        """Close the database connection.

        Safe to call even if not connected.
        """
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def init_schema(self) -> None:
        """Initialize the database schema.

        Creates all required tables if they don't exist.
        Safe to call multiple times (idempotent).
        """
        if self._conn is None:
            raise RuntimeError("Database not connected. Call connect() first.")
        self._conn.executescript(_SCHEMA_SQL)
        
        # Migrations
        try:
            self._conn.execute("ALTER TABLE retention_rules ADD COLUMN continuation_token TEXT;")
            self._conn.commit()
        except sqlite3.OperationalError:
            pass # Column already exists

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Execute a SQL query and return the cursor.

        Args:
            sql: SQL query string with optional ``?`` placeholders.
            params: Tuple of parameter values for the placeholders.

        Returns:
            sqlite3.Cursor with query results.

        Raises:
            RuntimeError: If the database is not connected.
        """
        if self._conn is None:
            raise RuntimeError("Database not connected. Call connect() first.")
        cursor = self._conn.execute(sql, params)
        self._conn.commit()
        return cursor

    def __enter__(self) -> "Database":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()
