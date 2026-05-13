"""Tests for WorkerRepository — Phase 5 TDD."""

import os
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from s3_retention.models.active_worker import ActiveWorker
from s3_retention.repositories.worker_repository import WorkerRepository


class TestWorkerRepositoryRegister:
    """Test worker registration."""

    def test_register_worker(self, db):
        """Should register a worker in the database."""
        repo = WorkerRepository(db)
        worker = ActiveWorker(
            worker_id="worker-abc-123",
            pid=os.getpid(),
            started_at=datetime.utcnow(),
        )
        repo.register(worker)
        assert repo.count_active() == 1

    def test_register_multiple_workers(self, db):
        """Should track multiple active workers."""
        repo = WorkerRepository(db)
        for i in range(3):
            worker = ActiveWorker(
                worker_id=f"worker-{i}",
                pid=os.getpid(),
                started_at=datetime.utcnow(),
            )
            repo.register(worker)
        assert repo.count_active() == 3


class TestWorkerRepositoryUnregister:
    """Test worker unregistration."""

    def test_unregister_removes_worker(self, db):
        """Unregistering should remove the worker from active tracking."""
        repo = WorkerRepository(db)
        worker = ActiveWorker("worker-abc", os.getpid(), datetime.utcnow())
        repo.register(worker)
        assert repo.count_active() == 1
        repo.unregister("worker-abc")
        assert repo.count_active() == 0

    def test_unregister_nonexistent_does_not_raise(self, db):
        """Unregistering a non-existent worker should not raise."""
        repo = WorkerRepository(db)
        repo.unregister("nonexistent")  # Should not raise


class TestWorkerRepositoryCountAndList:
    """Test counting and listing active workers."""

    def test_count_active_empty(self, db):
        """Should return 0 when no workers are registered."""
        repo = WorkerRepository(db)
        assert repo.count_active() == 0

    def test_list_active_returns_all_workers(self, db):
        """Should return all registered workers."""
        repo = WorkerRepository(db)
        for i in range(2):
            repo.register(ActiveWorker(f"worker-{i}", os.getpid(), datetime.utcnow()))
        workers = repo.list_active()
        assert len(workers) == 2
        assert {w.worker_id for w in workers} == {"worker-0", "worker-1"}


class TestWorkerRepositoryCleanupStale:
    """Test stale worker cleanup."""

    def test_cleanup_removes_dead_process_workers(self, db):
        """Workers whose PIDs no longer exist should be cleaned up."""
        repo = WorkerRepository(db)
        # Use a PID that almost certainly doesn't exist
        dead_pid = 999999
        worker = ActiveWorker("stale-worker", dead_pid, datetime.utcnow())
        repo.register(worker)
        assert repo.count_active() == 1
        repo.cleanup_stale(timeout_seconds=3600)
        assert repo.count_active() == 0

    def test_cleanup_keeps_alive_process_workers(self, db):
        """Workers whose PIDs are alive should not be cleaned up."""
        repo = WorkerRepository(db)
        # Use current process PID — it's definitely alive
        worker = ActiveWorker("alive-worker", os.getpid(), datetime.utcnow())
        repo.register(worker)
        repo.cleanup_stale(timeout_seconds=3600)
        assert repo.count_active() == 1

    def test_cleanup_removes_timed_out_workers(self, db):
        """Workers older than timeout should be cleaned up regardless of PID."""
        repo = WorkerRepository(db)
        old_time = datetime.utcnow() - timedelta(seconds=7200)
        worker = ActiveWorker("old-worker", os.getpid(), old_time)
        repo.register(worker)

        # Insert with the old timestamp directly
        db.execute(
            "UPDATE active_workers SET started_at = ? WHERE worker_id = ?",
            (old_time.isoformat(), "old-worker"),
        )

        repo.cleanup_stale(timeout_seconds=3600)
        assert repo.count_active() == 0
