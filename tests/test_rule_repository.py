"""Tests for RuleRepository — Phase 3 TDD."""

import pytest

from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.rule_repository import RuleRepository


class TestRuleRepositoryAdd:
    """Test adding retention rules."""

    def test_add_returns_rule_id(self, db):
        """Adding a rule should return its database ID."""
        repo = RuleRepository(db)
        rule = RetentionRule(
            profile_name="prod",
            bucket="my-bucket",
            prefix="logs/",
            retention_days=30,
        )
        rule_id = repo.add(rule)
        assert rule_id == 1

    def test_add_multiple_rules_increments_id(self, db):
        """Each new rule should get an incrementing ID."""
        repo = RuleRepository(db)
        id1 = repo.add(RetentionRule("prod", "bucket-a", "logs/", 30))
        id2 = repo.add(RetentionRule("prod", "bucket-b", "data/", 60))
        assert id2 > id1

    def test_add_duplicate_bucket_prefix_raises(self, db):
        """Adding a rule with duplicate (bucket, prefix) should raise."""
        repo = RuleRepository(db)
        repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))
        with pytest.raises(Exception):
            repo.add(RetentionRule("prod", "my-bucket", "logs/", 60))


class TestRuleRepositoryGet:
    """Test retrieving rules."""

    def test_get_existing_rule(self, db):
        """Should return the correct rule by ID."""
        repo = RuleRepository(db)
        rule_id = repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))
        rule = repo.get(rule_id)
        assert rule is not None
        assert rule.id == rule_id
        assert rule.profile_name == "prod"
        assert rule.bucket == "my-bucket"
        assert rule.prefix == "logs/"
        assert rule.retention_days == 30
        assert rule.status == "active"

    def test_get_nonexistent_rule_returns_none(self, db):
        """Should return None for a non-existent rule ID."""
        repo = RuleRepository(db)
        assert repo.get(999) is None


class TestRuleRepositoryList:
    """Test listing rules."""

    def test_list_all_returns_all_rules(self, db):
        """Should return all rules regardless of status."""
        repo = RuleRepository(db)
        repo.add(RetentionRule("prod", "bucket-a", "logs/", 30))
        repo.add(RetentionRule("prod", "bucket-b", "data/", 60))
        rules = repo.list_all()
        assert len(rules) == 2

    def test_list_all_empty_database(self, db):
        """Should return empty list when no rules exist."""
        repo = RuleRepository(db)
        assert repo.list_all() == []

    def test_list_active_excludes_deleted_and_paused(self, db):
        """Should only return active rules."""
        repo = RuleRepository(db)
        repo.add(RetentionRule("prod", "bucket-a", "logs/", 30, status="active"))
        repo.add(RetentionRule("prod", "bucket-b", "data/", 60, status="paused"))
        repo.add(RetentionRule("prod", "bucket-c", "tmp/", 7, status="deleted"))
        active = repo.list_active()
        assert len(active) == 1
        assert active[0].prefix == "logs/"


class TestRuleRepositoryUpdate:
    """Test updating rules."""

    def test_update_retention_days(self, db):
        """Should update the retention_days field."""
        repo = RuleRepository(db)
        rule_id = repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))
        rule = repo.get(rule_id)
        rule.retention_days = 60
        repo.update(rule)
        updated = repo.get(rule_id)
        assert updated.retention_days == 60

    def test_update_status(self, db):
        """Should update the status field."""
        repo = RuleRepository(db)
        rule_id = repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))
        rule = repo.get(rule_id)
        rule.status = "paused"
        repo.update(rule)
        updated = repo.get(rule_id)
        assert updated.status == "paused"


class TestRuleRepositoryDelete:
    """Test soft-deleting rules."""

    def test_delete_sets_status_to_deleted(self, db):
        """Delete should soft-delete by setting status to 'deleted'."""
        repo = RuleRepository(db)
        rule_id = repo.add(RetentionRule("prod", "my-bucket", "logs/", 30))
        repo.delete(rule_id)
        rule = repo.get(rule_id)
        assert rule.status == "deleted"

    def test_delete_nonexistent_rule_does_not_raise(self, db):
        """Deleting a non-existent rule should not raise."""
        repo = RuleRepository(db)
        repo.delete(999)  # Should not raise
