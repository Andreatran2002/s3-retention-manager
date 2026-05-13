"""Application configuration management."""

from dataclasses import dataclass
from typing import Optional

from s3_retention.database import Database

# Default configuration values
_DEFAULTS = {
    "worker_count": "2",
    "stale_worker_timeout": "3600",
    "db_path": "./data/retention.db",
}


@dataclass
class Config:
    """Application configuration.

    Attributes:
        worker_count: Default number of parallel workers.
        stale_worker_timeout: Seconds before a worker is considered stale.
        db_path: Path to the SQLite database file.
    """

    worker_count: int = 2
    stale_worker_timeout: int = 3600
    db_path: str = "./data/retention.db"

    @classmethod
    def load_from_db(cls, db: Database) -> "Config":
        """Load configuration from the database.

        Falls back to defaults for missing keys.

        Args:
            db: An initialized Database instance.

        Returns:
            A Config instance with values from DB or defaults.
        """
        config = cls()
        for key in _DEFAULTS:
            cursor = db.execute(
                "SELECT value FROM config WHERE key = ?", (key,)
            )
            row = cursor.fetchone()
            if row is not None:
                value = row[0]
                if key == "worker_count":
                    config.worker_count = int(value)
                elif key == "stale_worker_timeout":
                    config.stale_worker_timeout = int(value)
                elif key == "db_path":
                    config.db_path = value
        return config

    def save_to_db(self, db: Database) -> None:
        """Save current configuration to the database.

        Args:
            db: An initialized Database instance.
        """
        for key, value in self._as_dict().items():
            db.execute(
                """INSERT INTO config (key, value, updated_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(key) DO UPDATE SET
                   value = excluded.value,
                   updated_at = CURRENT_TIMESTAMP""",
                (key, str(value)),
            )

    def set_value(self, db: Database, key: str, value: str) -> None:
        """Set a single configuration value.

        Args:
            db: An initialized Database instance.
            key: The configuration key.
            value: The configuration value.

        Raises:
            ValueError: If the key is not a valid configuration key.
        """
        if key not in _DEFAULTS:
            raise ValueError(
                f"Unknown config key: '{key}'. Valid keys: {list(_DEFAULTS.keys())}"
            )
        db.execute(
            """INSERT INTO config (key, value, updated_at)
               VALUES (?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(key) DO UPDATE SET
               value = excluded.value,
               updated_at = CURRENT_TIMESTAMP""",
            (key, value),
        )
        # Update in-memory value
        if key == "worker_count":
            self.worker_count = int(value)
        elif key == "stale_worker_timeout":
            self.stale_worker_timeout = int(value)
        elif key == "db_path":
            self.db_path = value

    def get_all(self, db: Database) -> dict:
        """Get all configuration values as a dict.

        Args:
            db: An initialized Database instance.

        Returns:
            Dict of key-value pairs.
        """
        result = dict(_DEFAULTS)
        cursor = db.execute("SELECT key, value FROM config")
        for row in cursor.fetchall():
            result[row[0]] = row[1]
        return result

    def _as_dict(self) -> dict:
        return {
            "worker_count": self.worker_count,
            "stale_worker_timeout": self.stale_worker_timeout,
            "db_path": self.db_path,
        }
