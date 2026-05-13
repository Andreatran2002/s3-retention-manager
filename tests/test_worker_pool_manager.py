"""Tests for WorkerPoolManager — Phase 8 TDD."""

import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from s3_retention.models.active_worker import ActiveWorker
from s3_retention.models.aws_profile import AWSProfile
from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository
from s3_retention.repositories.rule_repository import RuleRepository
from s3_retention.repositories.worker_repository import WorkerRepository
from s3_retention.services.worker_pool_manager import WorkerPoolManager, WorkerPoolResult


@pytest.fixture
def rule_repo(db):
    """Create a RuleRepository with test DB."""
    return RuleRepository(db)


@pytest.fixture
def worker_repo(db):
    """Create a WorkerRepository with test DB."""
    return WorkerRepository(db)


@pytest.fixture
def log_repo(db):
    """Create an ExecutionLogRepository with test DB."""
    return ExecutionLogRepository(db)


@pytest.fixture
def mock_profile_loader():
    """Create a mock ProfileLoader."""
    loader = MagicMock()
    loader.load_profile.return_value = AWSProfile(
        name="test",
        access_key="AKIATEST",
        secret_key="SECRETTEST",
        region="us-east-1",
    )
    return loader


@pytest.fixture
def pool_manager(rule_repo, worker_repo, log_repo, mock_profile_loader):
    """Create a WorkerPoolManager with test dependencies."""
    return WorkerPoolManager(
        worker_count=3,
        rule_repo=rule_repo,
        worker_repo=worker_repo,
        log_repo=log_repo,
        profile_loader=mock_profile_loader,
    )


class TestWorkerPoolManagerCanStart:
    """Test concurrency guard logic."""

    def test_can_start_when_no_workers_running(self, pool_manager):
        """Should allow start when no workers are active."""
        assert pool_manager.can_start() is True

    def test_can_start_when_below_limit(self, pool_manager, worker_repo):
        """Should allow start when active workers < worker_count."""
        worker_repo.register(ActiveWorker("w-1", os.getpid(), datetime.utcnow()))
        assert pool_manager.can_start() is True

    def test_cannot_start_when_at_limit(self, pool_manager, worker_repo):
        """Should block start when active workers = worker_count."""
        for i in range(3):
            worker_repo.register(ActiveWorker(f"w-{i}", os.getpid(), datetime.utcnow()))
        assert pool_manager.can_start() is False

    def test_cannot_start_when_over_limit(self, pool_manager, worker_repo):
        """Should block start when active workers > worker_count."""
        for i in range(5):
            worker_repo.register(ActiveWorker(f"w-{i}", os.getpid(), datetime.utcnow()))
        assert pool_manager.can_start() is False


class TestWorkerPoolManagerRun:
    """Test the run execution flow."""

    def test_run_skips_when_at_capacity(self, pool_manager, worker_repo):
        """Should return skipped result when worker_count reached."""
        for i in range(3):
            worker_repo.register(ActiveWorker(f"w-{i}", os.getpid(), datetime.utcnow()))

        result = pool_manager.run()
        assert result.skipped is True
        assert result.reason == "worker_count reached"

    def test_run_returns_empty_when_no_rules(self, pool_manager):
        """Should return empty result when no active rules exist."""
        result = pool_manager.run()
        assert result.skipped is False
        assert result.rules_processed == 0

    @patch("s3_retention.services.worker_pool_manager.RetentionEnforcer")
    def test_run_processes_active_rules(self, mock_enforcer_cls, pool_manager, rule_repo):
        """Should process all active rules."""
        # Add test rules
        rule_repo.add(RetentionRule("test", "bucket-a", "logs/", 30))
        rule_repo.add(RetentionRule("test", "bucket-b", "data/", 60))

        # Mock the enforcer
        mock_enforcer = MagicMock()
        mock_enforcer.enforce.return_value = ExecutionLog(
            rule_id=1,
            worker_id="test-worker",
            started_at=datetime.utcnow(),
            status="completed",
            objects_scanned=10,
            objects_deleted=3,
        )
        mock_enforcer_cls.return_value = mock_enforcer

        result = pool_manager.run()
        assert result.skipped is False
        assert result.rules_processed == 2

    @patch("s3_retention.services.worker_pool_manager.RetentionEnforcer")
    def test_run_cleans_up_workers_after_completion(
        self, mock_enforcer_cls, pool_manager, rule_repo, worker_repo
    ):
        """Workers should be unregistered after run completes."""
        rule_repo.add(RetentionRule("test", "bucket-a", "logs/", 30))

        mock_enforcer = MagicMock()
        mock_enforcer.enforce.return_value = ExecutionLog(
            rule_id=1, worker_id="w", started_at=datetime.utcnow(), status="completed",
        )
        mock_enforcer_cls.return_value = mock_enforcer

        pool_manager.run()
        # All workers should be cleaned up
        assert worker_repo.count_active() == 0

    @patch("s3_retention.services.worker_pool_manager.RetentionEnforcer")
    def test_run_dry_run_does_not_delete(self, mock_enforcer_cls, pool_manager, rule_repo):
        """Dry run should pass dry_run=True to enforcer."""
        rule_repo.add(RetentionRule("test", "bucket-a", "logs/", 30))

        mock_enforcer = MagicMock()
        mock_enforcer.enforce.return_value = ExecutionLog(
            rule_id=1, worker_id="w", started_at=datetime.utcnow(), status="completed",
        )
        mock_enforcer_cls.return_value = mock_enforcer

        pool_manager.run(dry_run=True)
        mock_enforcer.enforce.assert_called_once()
        call_kwargs = mock_enforcer.enforce.call_args
        assert call_kwargs.kwargs.get("dry_run") is True or call_kwargs[1].get("dry_run") is True


class TestWorkerPoolResult:
    """Test the result dataclass."""

    def test_skipped_result(self):
        """Should represent a skipped run."""
        result = WorkerPoolResult(skipped=True, reason="worker_count reached")
        assert result.skipped is True
        assert result.rules_processed == 0

    def test_completed_result(self):
        """Should represent a completed run."""
        result = WorkerPoolResult(skipped=False, rules_processed=5, total_deleted=42)
        assert result.skipped is False
        assert result.rules_processed == 5
        assert result.total_deleted == 42
