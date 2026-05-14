"""Execution log data model."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ExecutionLog:
    """A record of a single retention enforcement execution.

    Attributes:
        rule_id: Foreign key to the retention rule that was enforced.
        worker_id: UUID of the worker that processed this rule.
        started_at: When the enforcement started.
        finished_at: When the enforcement finished (None if still running).
        objects_scanned: Number of S3 objects scanned.
        objects_deleted: Number of S3 objects deleted.
        status: Execution status — ``running``, ``completed``, or ``failed``.
        error_message: Error details if status is ``failed``.
        id: Database primary key (None for new logs).
    """

    rule_id: int
    worker_id: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    objects_scanned: int = 0
    objects_deleted: int = 0
    status: str = "running"
    error_message: Optional[str] = None
    id: Optional[int] = None

    @classmethod
    def from_row(cls, row: dict) -> "ExecutionLog":
        """Create an ExecutionLog from a database row.

        Args:
            row: A dict-like object (e.g. sqlite3.Row) with column values.

        Returns:
            An ExecutionLog instance.
        """
        started_at = row["started_at"]
        if isinstance(started_at, str):
            started_at = datetime.fromisoformat(started_at)

        finished_at = row["finished_at"]
        if isinstance(finished_at, str):
            finished_at = datetime.fromisoformat(finished_at)

        return cls(
            id=row["id"],
            rule_id=row["rule_id"],
            worker_id=row["worker_id"],
            started_at=started_at,
            finished_at=finished_at,
            objects_scanned=row["objects_scanned"],
            objects_deleted=row["objects_deleted"],
            status=row["status"],
            error_message=row["error_message"],
        )
