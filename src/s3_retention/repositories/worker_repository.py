"""Repository for active worker tracking and concurrency control."""

import os
from datetime import datetime, timedelta
from typing import List

from s3_retention.database import Database
from s3_retention.models.active_worker import ActiveWorker


class WorkerRepository:
    """Manages active worker records for concurrency control.

    Args:
        db: An initialized Database instance.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def register(self, worker: ActiveWorker) -> None:
        """Register an active worker.

        Args:
            worker: The ActiveWorker to track.
        """
        self._db.execute(
            "INSERT INTO active_workers (worker_id, pid, started_at) VALUES (?, ?, ?)",
            (worker.worker_id, worker.pid, worker.started_at.isoformat()),
        )

    def unregister(self, worker_id: str) -> None:
        """Remove a worker from active tracking.

        Args:
            worker_id: The worker's UUID.
        """
        self._db.execute(
            "DELETE FROM active_workers WHERE worker_id = ?",
            (worker_id,),
        )

    def count_active(self) -> int:
        """Count the number of currently active workers.

        Returns:
            The number of active worker records.
        """
        cursor = self._db.execute("SELECT COUNT(*) FROM active_workers")
        return cursor.fetchone()[0]

    def list_active(self) -> List[ActiveWorker]:
        """List all active workers.

        Returns:
            A list of ActiveWorker records.
        """
        cursor = self._db.execute(
            "SELECT * FROM active_workers ORDER BY started_at"
        )
        return [ActiveWorker.from_row(row) for row in cursor.fetchall()]

    def cleanup_stale(self, timeout_seconds: int = 3600) -> int:
        """Remove stale workers whose processes no longer exist or have timed out.

        A worker is considered stale if:
        1. Its PID no longer corresponds to a running process, OR
        2. It has been running longer than ``timeout_seconds``.

        Args:
            timeout_seconds: Maximum allowed runtime in seconds.

        Returns:
            The number of stale workers removed.
        """
        workers = self.list_active()
        removed = 0

        for worker in workers:
            is_stale = False

            # Check if process still exists
            try:
                os.kill(worker.pid, 0)
            except OSError:
                is_stale = True

            # Check timeout
            if isinstance(worker.started_at, str):
                started = datetime.fromisoformat(worker.started_at)
            else:
                started = worker.started_at

            age = (datetime.utcnow() - started).total_seconds()
            if age > timeout_seconds:
                is_stale = True

            if is_stale:
                self.unregister(worker.worker_id)
                removed += 1

        return removed
