"""Active worker data model."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class ActiveWorker:
    """Tracks a currently running worker for concurrency control.

    Attributes:
        worker_id: UUID of the worker.
        pid: OS process ID running this worker.
        started_at: When the worker started.
    """

    worker_id: str
    pid: int
    started_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "ActiveWorker":
        """Create an ActiveWorker from a database row.

        Args:
            row: A dict-like object (e.g. sqlite3.Row) with column values.

        Returns:
            An ActiveWorker instance.
        """
        return cls(
            worker_id=row["worker_id"],
            pid=row["pid"],
            started_at=row["started_at"],
        )
