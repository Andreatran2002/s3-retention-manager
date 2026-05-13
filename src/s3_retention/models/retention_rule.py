"""Retention rule data model."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional


@dataclass
class RetentionRule:
    """A retention policy for an S3 prefix.

    Attributes:
        profile_name: AWS profile name to use for S3 access.
        bucket: S3 bucket name.
        prefix: S3 key prefix (directory-style, e.g. ``logs/nginx/``).
        retention_days: Number of days to retain objects before deletion.
        status: Rule status — ``active``, ``paused``, or ``deleted``.
        id: Database primary key (None for new rules).
        created_at: When the rule was created.
        updated_at: When the rule was last modified.
    """

    profile_name: str
    bucket: str
    prefix: str
    retention_days: int
    status: str = "active"
    id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    def is_expired(self, obj_last_modified: datetime) -> bool:
        """Check if an object has exceeded the retention period.

        Args:
            obj_last_modified: The object's LastModified timestamp.

        Returns:
            True if the object is older than ``retention_days``.
        """
        cutoff = datetime.utcnow() - timedelta(days=self.retention_days)
        return obj_last_modified <= cutoff

    @classmethod
    def from_row(cls, row: dict) -> "RetentionRule":
        """Create a RetentionRule from a database row.

        Args:
            row: A dict-like object (e.g. sqlite3.Row) with column values.

        Returns:
            A RetentionRule instance.
        """
        return cls(
            id=row["id"],
            profile_name=row["profile_name"],
            bucket=row["bucket"],
            prefix=row["prefix"],
            retention_days=row["retention_days"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
