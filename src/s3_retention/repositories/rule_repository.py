"""Repository for retention rule CRUD operations."""

from typing import List, Optional

from s3_retention.database import Database
from s3_retention.models.retention_rule import RetentionRule


class RuleRepository:
    """Manages retention rules in the SQLite database.

    Args:
        db: An initialized Database instance.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, rule: RetentionRule) -> int:
        """Add a new retention rule.

        Args:
            rule: The RetentionRule to persist.

        Returns:
            The auto-generated ID of the new rule.

        Raises:
            sqlite3.IntegrityError: If a rule with the same (bucket, prefix) exists.
        """
        cursor = self._db.execute(
            """INSERT INTO retention_rules
               (profile_name, bucket, prefix, retention_days, status)
               VALUES (?, ?, ?, ?, ?)""",
            (rule.profile_name, rule.bucket, rule.prefix,
             rule.retention_days, rule.status),
        )
        return cursor.lastrowid

    def get(self, rule_id: int) -> Optional[RetentionRule]:
        """Get a retention rule by ID.

        Args:
            rule_id: The rule's primary key.

        Returns:
            The RetentionRule, or None if not found.
        """
        cursor = self._db.execute(
            "SELECT * FROM retention_rules WHERE id = ?", (rule_id,)
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return RetentionRule.from_row(row)

    def list_all(self) -> List[RetentionRule]:
        """List all retention rules.

        Returns:
            A list of all RetentionRule records.
        """
        cursor = self._db.execute(
            "SELECT * FROM retention_rules ORDER BY id"
        )
        return [RetentionRule.from_row(row) for row in cursor.fetchall()]

    def list_active(self) -> List[RetentionRule]:
        """List only active retention rules.

        Returns:
            A list of RetentionRule records with status='active'.
        """
        cursor = self._db.execute(
            "SELECT * FROM retention_rules WHERE status = 'active' ORDER BY id"
        )
        return [RetentionRule.from_row(row) for row in cursor.fetchall()]

    def update(self, rule: RetentionRule) -> None:
        """Update an existing retention rule.

        Args:
            rule: The RetentionRule with updated fields. Must have a valid ``id``.
        """
        self._db.execute(
            """UPDATE retention_rules
               SET profile_name = ?, bucket = ?, prefix = ?,
                   retention_days = ?, status = ?,
                   continuation_token = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (rule.profile_name, rule.bucket, rule.prefix,
             rule.retention_days, rule.status,
             rule.continuation_token, rule.id),
        )

    def delete(self, rule_id: int) -> None:
        """Hard-delete a retention rule and its execution logs.

        Args:
            rule_id: The rule's primary key.
        """
        self._db.execute(
            "DELETE FROM execution_logs WHERE rule_id = ?",
            (rule_id,),
        )
        self._db.execute(
            "DELETE FROM retention_rules WHERE id = ?",
            (rule_id,),
        )
