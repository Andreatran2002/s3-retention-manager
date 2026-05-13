"""Tests for RetentionEnforcer — Phase 7 TDD."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from s3_retention.models.aws_profile import AWSProfile
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository
from s3_retention.repositories.rule_repository import RuleRepository
from s3_retention.services.retention_enforcer import RetentionEnforcer


@pytest.fixture
def mock_s3_client():
    """Create a mock S3 client."""
    return MagicMock()


@pytest.fixture
def profile(mock_s3_client):
    """Create a test AWS profile with mocked S3 client."""
    p = AWSProfile(
        name="test",
        access_key="AKIATEST",
        secret_key="SECRETTEST",
        region="us-east-1",
    )
    p.get_s3_client = MagicMock(return_value=mock_s3_client)
    return p


@pytest.fixture
def rule(db):
    """Create a test retention rule persisted in the DB."""
    from s3_retention.repositories.rule_repository import RuleRepository
    repo = RuleRepository(db)
    rule = RetentionRule(
        profile_name="test",
        bucket="test-bucket",
        prefix="logs/nginx/",
        retention_days=30,
    )
    rule_id = repo.add(rule)
    rule.id = rule_id
    return rule


@pytest.fixture
def enforcer(db, profile):
    """Create a RetentionEnforcer with test dependencies."""
    log_repo = ExecutionLogRepository(db)
    return RetentionEnforcer(
        profile=profile,
        log_repo=log_repo,
    )


class TestRetentionEnforcerListExpiredObjects:
    """Test expired object detection."""

    def test_identifies_expired_objects(self, enforcer, mock_s3_client, rule):
        """Should identify objects older than retention period."""
        now = datetime.utcnow()
        expired_date = now - timedelta(days=31)
        recent_date = now - timedelta(days=10)

        mock_s3_client.list_objects_v2.return_value = {
            "Contents": [
                {"Key": "logs/nginx/old.log", "LastModified": expired_date, "Size": 1024},
                {"Key": "logs/nginx/new.log", "LastModified": recent_date, "Size": 2048},
            ],
            "IsTruncated": False,
        }

        expired = enforcer._list_expired_objects(rule, mock_s3_client)
        assert len(expired) == 1
        assert expired[0]["Key"] == "logs/nginx/old.log"

    def test_handles_empty_bucket(self, enforcer, mock_s3_client, rule):
        """Should return empty list when no objects exist."""
        mock_s3_client.list_objects_v2.return_value = {
            "IsTruncated": False,
        }

        expired = enforcer._list_expired_objects(rule, mock_s3_client)
        assert expired == []

    def test_handles_pagination(self, enforcer, mock_s3_client, rule):
        """Should handle paginated S3 responses."""
        expired_date = datetime.utcnow() - timedelta(days=31)

        # First page
        mock_s3_client.list_objects_v2.side_effect = [
            {
                "Contents": [
                    {"Key": "logs/nginx/a.log", "LastModified": expired_date, "Size": 100},
                ],
                "IsTruncated": True,
                "NextContinuationToken": "token123",
            },
            {
                "Contents": [
                    {"Key": "logs/nginx/b.log", "LastModified": expired_date, "Size": 200},
                ],
                "IsTruncated": False,
            },
        ]

        expired = enforcer._list_expired_objects(rule, mock_s3_client)
        assert len(expired) == 2
        assert mock_s3_client.list_objects_v2.call_count == 2


class TestRetentionEnforcerDeleteObjects:
    """Test object deletion."""

    def test_delete_objects_in_batches(self, enforcer, mock_s3_client):
        """Should delete objects using batch delete."""
        objects = [
            {"Key": f"logs/nginx/file{i}.log"} for i in range(5)
        ]

        mock_s3_client.delete_objects.return_value = {
            "Deleted": [{"Key": obj["Key"]} for obj in objects]
        }

        deleted_count = enforcer._delete_objects("test-bucket", objects, mock_s3_client)
        assert deleted_count == 5
        mock_s3_client.delete_objects.assert_called_once()

    def test_delete_empty_list(self, enforcer, mock_s3_client):
        """Should return 0 when no objects to delete."""
        deleted_count = enforcer._delete_objects("test-bucket", [], mock_s3_client)
        assert deleted_count == 0
        mock_s3_client.delete_objects.assert_not_called()

    def test_delete_handles_large_batch(self, enforcer, mock_s3_client):
        """Should split deletes into batches of 1000 (S3 limit)."""
        objects = [{"Key": f"logs/file{i}.log"} for i in range(1500)]

        mock_s3_client.delete_objects.return_value = {
            "Deleted": [{"Key": f"logs/file{i}.log"} for i in range(1000)]
        }

        enforcer._delete_objects("test-bucket", objects, mock_s3_client)
        assert mock_s3_client.delete_objects.call_count == 2  # 1000 + 500


class TestRetentionEnforcerEnforce:
    """Test full enforcement flow."""

    def test_enforce_deletes_expired_objects(self, enforcer, mock_s3_client, rule):
        """Should scan, filter, and delete expired objects."""
        expired_date = datetime.utcnow() - timedelta(days=31)

        mock_s3_client.list_objects_v2.return_value = {
            "Contents": [
                {"Key": "logs/nginx/old.log", "LastModified": expired_date, "Size": 1024},
            ],
            "IsTruncated": False,
        }
        mock_s3_client.delete_objects.return_value = {
            "Deleted": [{"Key": "logs/nginx/old.log"}]
        }

        log = enforcer.enforce(rule, worker_id="test-worker")
        assert log.status == "completed"
        assert log.objects_scanned == 1
        assert log.objects_deleted == 1

    def test_enforce_dry_run_does_not_delete(self, enforcer, mock_s3_client, rule):
        """Dry run should scan but not delete objects."""
        expired_date = datetime.utcnow() - timedelta(days=31)

        mock_s3_client.list_objects_v2.return_value = {
            "Contents": [
                {"Key": "logs/nginx/old.log", "LastModified": expired_date, "Size": 1024},
            ],
            "IsTruncated": False,
        }

        log = enforcer.enforce(rule, worker_id="test-worker", dry_run=True)
        assert log.status == "completed"
        assert log.objects_scanned == 1
        assert log.objects_deleted == 0
        mock_s3_client.delete_objects.assert_not_called()

    def test_enforce_handles_s3_error(self, enforcer, mock_s3_client, rule):
        """Should catch S3 errors and log them."""
        mock_s3_client.list_objects_v2.side_effect = Exception("S3 access denied")

        log = enforcer.enforce(rule, worker_id="test-worker")
        assert log.status == "failed"
        assert "S3 access denied" in log.error_message

    def test_enforce_creates_execution_log(self, db, enforcer, mock_s3_client, rule):
        """Should persist an execution log to the database."""
        mock_s3_client.list_objects_v2.return_value = {
            "Contents": [],
            "IsTruncated": False,
        }

        log = enforcer.enforce(rule, worker_id="test-worker")
        assert log.id is not None  # Should be persisted

        # Verify it's in the database
        log_repo = ExecutionLogRepository(db)
        db_log = log_repo.get(log.id)
        assert db_log is not None
        assert db_log.rule_id == rule.id
