"""Tests for data models — Phase 2 TDD."""

from datetime import datetime, timedelta

from s3_retention.models.aws_profile import AWSProfile
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.active_worker import ActiveWorker


class TestAWSProfile:
    """Test AWSProfile dataclass."""

    def test_create_profile(self):
        """Should create a profile with all fields."""
        profile = AWSProfile(
            name="production",
            access_key="AKIAIOSFODNN7EXAMPLE",
            secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            region="ap-southeast-1",
        )
        assert profile.name == "production"
        assert profile.access_key == "AKIAIOSFODNN7EXAMPLE"
        assert profile.secret_key == "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
        assert profile.region == "ap-southeast-1"

    def test_default_region(self):
        """Region should default to us-east-1 if not specified."""
        profile = AWSProfile(
            name="default",
            access_key="AKIAIOSFODNN7EXAMPLE",
            secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        )
        assert profile.region == "us-east-1"

    def test_default_endpoint_url_is_none(self):
        """endpoint_url should default to None."""
        profile = AWSProfile(
            name="default",
            access_key="AKIATEST",
            secret_key="SECRETTEST",
        )
        assert profile.endpoint_url is None

    def test_custom_endpoint_url(self):
        """Should accept a custom endpoint_url for S3-compatible services."""
        profile = AWSProfile(
            name="minio",
            access_key="AKIATEST",
            secret_key="SECRETTEST",
            endpoint_url="http://localhost:9000",
        )
        assert profile.endpoint_url == "http://localhost:9000"


class TestRetentionRule:
    """Test RetentionRule dataclass."""

    def test_create_rule(self):
        """Should create a rule with all required fields."""
        rule = RetentionRule(
            profile_name="prod",
            bucket="my-bucket",
            prefix="logs/nginx/",
            retention_days=30,
        )
        assert rule.profile_name == "prod"
        assert rule.bucket == "my-bucket"
        assert rule.prefix == "logs/nginx/"
        assert rule.retention_days == 30
        assert rule.status == "active"
        assert rule.id is None

    def test_is_expired_returns_true_for_old_objects(self):
        """Objects older than retention_days should be expired."""
        rule = RetentionRule(
            profile_name="prod",
            bucket="my-bucket",
            prefix="logs/",
            retention_days=30,
        )
        old_date = datetime.utcnow() - timedelta(days=31)
        assert rule.is_expired(old_date) is True

    def test_is_expired_returns_false_for_recent_objects(self):
        """Objects newer than retention_days should not be expired."""
        rule = RetentionRule(
            profile_name="prod",
            bucket="my-bucket",
            prefix="logs/",
            retention_days=30,
        )
        recent_date = datetime.utcnow() - timedelta(days=10)
        assert rule.is_expired(recent_date) is False

    def test_is_expired_boundary_exact_retention_days(self):
        """Objects exactly at retention_days boundary should be expired."""
        rule = RetentionRule(
            profile_name="prod",
            bucket="my-bucket",
            prefix="logs/",
            retention_days=30,
        )
        boundary_date = datetime.utcnow() - timedelta(days=30)
        assert rule.is_expired(boundary_date) is True

    def test_from_row(self):
        """Should create RetentionRule from a database row dict."""
        row = {
            "id": 1,
            "profile_name": "prod",
            "bucket": "my-bucket",
            "prefix": "logs/",
            "retention_days": 30,
            "status": "active",
            "created_at": "2026-01-01 00:00:00",
            "updated_at": "2026-01-01 00:00:00",
        }
        rule = RetentionRule.from_row(row)
        assert rule.id == 1
        assert rule.profile_name == "prod"
        assert rule.status == "active"


class TestExecutionLog:
    """Test ExecutionLog dataclass."""

    def test_create_log(self):
        """Should create an execution log with defaults."""
        log = ExecutionLog(
            rule_id=1,
            worker_id="worker-abc-123",
            started_at=datetime.utcnow(),
        )
        assert log.rule_id == 1
        assert log.worker_id == "worker-abc-123"
        assert log.objects_scanned == 0
        assert log.objects_deleted == 0
        assert log.status == "running"
        assert log.error_message is None

    def test_from_row(self):
        """Should create ExecutionLog from a database row dict."""
        now = datetime.utcnow().isoformat()
        row = {
            "id": 42,
            "rule_id": 1,
            "worker_id": "worker-abc",
            "started_at": now,
            "finished_at": None,
            "objects_scanned": 100,
            "objects_deleted": 25,
            "status": "completed",
            "error_message": None,
        }
        log = ExecutionLog.from_row(row)
        assert log.id == 42
        assert log.objects_scanned == 100
        assert log.status == "completed"


class TestActiveWorker:
    """Test ActiveWorker dataclass."""

    def test_create_worker(self):
        """Should create an active worker."""
        now = datetime.utcnow()
        worker = ActiveWorker(
            worker_id="worker-abc-123",
            pid=12345,
            started_at=now,
        )
        assert worker.worker_id == "worker-abc-123"
        assert worker.pid == 12345
        assert worker.started_at == now

    def test_from_row(self):
        """Should create ActiveWorker from a database row dict."""
        row = {
            "worker_id": "worker-abc",
            "pid": 12345,
            "started_at": "2026-01-01 00:00:00",
        }
        worker = ActiveWorker.from_row(row)
        assert worker.worker_id == "worker-abc"
        assert worker.pid == 12345
