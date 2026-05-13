"""Tests for ExecutionLogRepository — Phase 6 TDD."""

from datetime import datetime

import pytest

from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository
from s3_retention.repositories.rule_repository import RuleRepository


@pytest.fixture
def rule_id(db):
    """Create a retention rule and return its ID."""
    repo = RuleRepository(db)
    return repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))


class TestExecutionLogRepositoryAdd:
    """Test adding execution logs."""

    def test_add_returns_log_id(self, db, rule_id):
        """Adding a log should return its database ID."""
        repo = ExecutionLogRepository(db)
        log = ExecutionLog(
            rule_id=rule_id,
            worker_id="worker-abc",
            started_at=datetime.utcnow(),
        )
        log_id = repo.add(log)
        assert log_id >= 1

    def test_add_multiple_logs(self, db, rule_id):
        """Should support multiple logs for the same rule."""
        repo = ExecutionLogRepository(db)
        ids = []
        for i in range(3):
            log = ExecutionLog(
                rule_id=rule_id,
                worker_id=f"worker-{i}",
                started_at=datetime.utcnow(),
            )
            ids.append(repo.add(log))
        assert len(set(ids)) == 3  # All unique IDs


class TestExecutionLogRepositoryUpdate:
    """Test updating execution logs."""

    def test_update_status_and_counts(self, db, rule_id):
        """Should update status, counts, and finished_at."""
        repo = ExecutionLogRepository(db)
        log = ExecutionLog(
            rule_id=rule_id,
            worker_id="worker-abc",
            started_at=datetime.utcnow(),
        )
        log_id = repo.add(log)

        log.id = log_id
        log.status = "completed"
        log.objects_scanned = 150
        log.objects_deleted = 42
        log.finished_at = datetime.utcnow()
        repo.update(log)

        updated = repo.get(log_id)
        assert updated.status == "completed"
        assert updated.objects_scanned == 150
        assert updated.objects_deleted == 42
        assert updated.finished_at is not None


class TestExecutionLogRepositoryQuery:
    """Test querying execution logs."""

    def test_get_by_rule(self, db, rule_id):
        """Should return logs for a specific rule."""
        repo = ExecutionLogRepository(db)
        for i in range(3):
            repo.add(ExecutionLog(rule_id=rule_id, worker_id=f"w-{i}", started_at=datetime.utcnow()))
        logs = repo.get_by_rule(rule_id)
        assert len(logs) == 3

    def test_get_by_rule_empty(self, db):
        """Should return empty list for a rule with no logs."""
        repo = ExecutionLogRepository(db)
        assert repo.get_by_rule(999) == []

    def test_get_recent(self, db, rule_id):
        """Should return the most recent logs limited by count."""
        repo = ExecutionLogRepository(db)
        for i in range(10):
            repo.add(ExecutionLog(rule_id=rule_id, worker_id=f"w-{i}", started_at=datetime.utcnow()))
        recent = repo.get_recent(limit=5)
        assert len(recent) == 5

    def test_get_returns_none_for_missing_id(self, db):
        """Should return None for a non-existent log ID."""
        repo = ExecutionLogRepository(db)
        assert repo.get(999) is None
