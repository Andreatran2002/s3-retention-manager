"""Tests for Database module — Phase 1 TDD."""

import os
import sqlite3

import pytest

from s3_retention.database import Database


class TestDatabaseConnection:
    """Test database connection lifecycle."""

    def test_connect_creates_db_file(self, tmp_db_path):
        """Database file should be created on connect."""
        db = Database(tmp_db_path)
        db.connect()
        assert os.path.exists(tmp_db_path)
        db.close()

    def test_connect_creates_parent_directory(self, tmp_path):
        """Connect should create parent directories if they don't exist."""
        db_path = os.path.join(str(tmp_path), "nested", "dir", "test.db")
        db = Database(db_path)
        db.connect()
        assert os.path.exists(db_path)
        db.close()

    def test_close_without_connect_does_not_raise(self, tmp_db_path):
        """Closing an unconnected database should not raise."""
        db = Database(tmp_db_path)
        db.close()  # Should not raise

    def test_double_connect_is_safe(self, tmp_db_path):
        """Calling connect twice should be safe (idempotent)."""
        db = Database(tmp_db_path)
        db.connect()
        db.connect()  # Should not raise
        db.close()

    def test_context_manager(self, tmp_db_path):
        """Database should work as a context manager."""
        with Database(tmp_db_path) as db:
            db.init_schema()
            result = db.execute("SELECT COUNT(*) FROM retention_rules")
            assert result.fetchone()[0] == 0
        # Connection should be closed after exiting context


class TestDatabaseSchema:
    """Test schema initialization."""

    def test_init_schema_creates_retention_rules_table(self, db):
        """Schema init should create retention_rules table."""
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='retention_rules'"
        )
        assert cursor.fetchone() is not None

    def test_init_schema_creates_execution_logs_table(self, db):
        """Schema init should create execution_logs table."""
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='execution_logs'"
        )
        assert cursor.fetchone() is not None

    def test_init_schema_creates_active_workers_table(self, db):
        """Schema init should create active_workers table."""
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='active_workers'"
        )
        assert cursor.fetchone() is not None

    def test_init_schema_creates_config_table(self, db):
        """Schema init should create config table."""
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='config'"
        )
        assert cursor.fetchone() is not None

    def test_init_schema_is_idempotent(self, db):
        """Calling init_schema multiple times should not raise."""
        db.init_schema()  # Second call should be safe
        db.init_schema()  # Third call should be safe

    def test_retention_rules_unique_constraint(self, db):
        """Duplicate (bucket, prefix) should raise IntegrityError."""
        db.execute(
            "INSERT INTO retention_rules (profile_name, bucket, prefix, retention_days) VALUES (?, ?, ?, ?)",
            ("prod", "my-bucket", "logs/", 30),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO retention_rules (profile_name, bucket, prefix, retention_days) VALUES (?, ?, ?, ?)",
                ("prod", "my-bucket", "logs/", 60),
            )


class TestDatabaseExecute:
    """Test query execution."""

    def test_execute_insert_and_select(self, db):
        """Should insert and select data correctly."""
        db.execute(
            "INSERT INTO retention_rules (profile_name, bucket, prefix, retention_days) VALUES (?, ?, ?, ?)",
            ("prod", "my-bucket", "logs/", 30),
        )
        cursor = db.execute("SELECT * FROM retention_rules")
        row = cursor.fetchone()
        assert row is not None
        assert row[1] == "prod"  # profile_name
        assert row[2] == "my-bucket"  # bucket
        assert row[3] == "logs/"  # prefix
        assert row[4] == 30  # retention_days

    def test_execute_with_no_params(self, db):
        """Execute should work without parameters."""
        cursor = db.execute("SELECT COUNT(*) FROM retention_rules")
        assert cursor.fetchone()[0] == 0

    def test_execute_returns_cursor(self, db):
        """Execute should return a sqlite3.Cursor."""
        cursor = db.execute("SELECT 1")
        assert isinstance(cursor, sqlite3.Cursor)
