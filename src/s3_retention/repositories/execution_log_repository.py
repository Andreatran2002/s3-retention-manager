"""Repository for execution log records."""

from typing import List, Optional

from s3_retention.database import Database
from s3_retention.models.execution_log import ExecutionLog


class ExecutionLogRepository:
    """Manages execution log records in the SQLite database.

    Args:
        db: An initialized Database instance.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, log: ExecutionLog) -> int:
        """Add a new execution log entry.

        Args:
            log: The ExecutionLog to persist.

        Returns:
            The auto-generated ID of the new log.
        """
        started_at = log.started_at
        if hasattr(started_at, "isoformat"):
            started_at = started_at.isoformat()

        cursor = self._db.execute(
            """INSERT INTO execution_logs
               (rule_id, worker_id, started_at, status)
               VALUES (?, ?, ?, ?)""",
            (log.rule_id, log.worker_id, started_at, log.status),
        )
        return cursor.lastrowid

    def get(self, log_id: int) -> Optional[ExecutionLog]:
        """Get an execution log by ID.

        Args:
            log_id: The log's primary key.

        Returns:
            The ExecutionLog, or None if not found.
        """
        cursor = self._db.execute(
            "SELECT * FROM execution_logs WHERE id = ?", (log_id,)
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return ExecutionLog.from_row(row)

    def update(self, log: ExecutionLog) -> None:
        """Update an existing execution log.

        Args:
            log: The ExecutionLog with updated fields. Must have a valid ``id``.
        """
        finished_at = log.finished_at
        if hasattr(finished_at, "isoformat") and finished_at is not None:
            finished_at = finished_at.isoformat()

        self._db.execute(
            """UPDATE execution_logs
               SET status = ?, objects_scanned = ?, objects_deleted = ?,
                   finished_at = ?, error_message = ?
               WHERE id = ?""",
            (log.status, log.objects_scanned, log.objects_deleted,
             finished_at, log.error_message, log.id),
        )

    def get_by_rule(self, rule_id: int) -> List[ExecutionLog]:
        """Get all execution logs for a specific rule.

        Args:
            rule_id: The retention rule's primary key.

        Returns:
            A list of ExecutionLog records ordered by started_at.
        """
        cursor = self._db.execute(
            "SELECT * FROM execution_logs WHERE rule_id = ? ORDER BY started_at",
            (rule_id,),
        )
        return [ExecutionLog.from_row(row) for row in cursor.fetchall()]

    def get_latest_by_rule(self, rule_id: int) -> Optional[ExecutionLog]:
        """Get the most recent execution log for a specific rule.

        Args:
            rule_id: The retention rule's primary key.

        Returns:
            The latest ExecutionLog record, or None if the rule has never been run.
        """
        cursor = self._db.execute(
            "SELECT * FROM execution_logs WHERE rule_id = ? ORDER BY started_at DESC LIMIT 1",
            (rule_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return ExecutionLog.from_row(row)

    def get_recent(self, limit: int = 20) -> List[ExecutionLog]:
        """Get the most recent execution logs.

        Args:
            limit: Maximum number of logs to return.

        Returns:
            A list of the most recent ExecutionLog records.
        """
        cursor = self._db.execute(
            "SELECT * FROM execution_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [ExecutionLog.from_row(row) for row in cursor.fetchall()]
