"""Tests for CLI commands — Phase 9 TDD."""

import os
import tempfile

import pytest
from click.testing import CliRunner

from s3_retention.cli import cli
from s3_retention.database import Database


@pytest.fixture
def runner():
    """Create a Click test runner."""
    return CliRunner()


@pytest.fixture
def tmp_db():
    """Create a temporary database for CLI tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        db = Database(db_path)
        db.connect()
        db.init_schema()
        db.close()
        yield db_path


@pytest.fixture
def credentials_file():
    """Create a temporary AWS credentials file."""
    content = """[default]
aws_access_key_id = AKIAIOSFODNN7DEFAULT
aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYDEFAULT

[production]
aws_access_key_id = AKIAIOSFODNN7PROD
aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYPROD
region = ap-southeast-1
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".credentials", delete=False) as f:
        f.write(content)
        f.flush()
        yield f.name
    os.unlink(f.name)


class TestCLIProfile:
    """Test profile commands."""

    def test_profile_list(self, runner, credentials_file):
        """Should list all available AWS profiles."""
        result = runner.invoke(cli, [
            "--credentials-path", credentials_file,
            "profile", "list",
        ])
        assert result.exit_code == 0
        assert "default" in result.output
        assert "production" in result.output

    def test_profile_show(self, runner, credentials_file):
        """Should show details of a specific profile."""
        result = runner.invoke(cli, [
            "--credentials-path", credentials_file,
            "profile", "show", "production",
        ])
        assert result.exit_code == 0
        assert "production" in result.output
        assert "ap-southeast-1" in result.output


class TestCLIRule:
    """Test rule commands."""

    def test_rule_add(self, runner, tmp_db, credentials_file):
        """Should add a retention rule."""
        result = runner.invoke(cli, [
            "--db-path", tmp_db,
            "--credentials-path", credentials_file,
            "rule", "add",
            "--profile", "production",
            "--bucket", "my-bucket",
            "--prefix", "logs/",
            "--retention-days", "30",
        ])
        assert result.exit_code == 0
        assert "added" in result.output.lower() or "created" in result.output.lower()

    def test_rule_list(self, runner, tmp_db, credentials_file):
        """Should list all rules."""
        # Add a rule first
        runner.invoke(cli, [
            "--db-path", tmp_db,
            "--credentials-path", credentials_file,
            "rule", "add",
            "--profile", "production",
            "--bucket", "my-bucket",
            "--prefix", "logs/",
            "--retention-days", "30",
        ])

        result = runner.invoke(cli, [
            "--db-path", tmp_db,
            "rule", "list",
        ])
        assert result.exit_code == 0
        assert "my-bucket" in result.output
        assert "logs/" in result.output

    def test_rule_show(self, runner, tmp_db, credentials_file):
        """Should show details of a specific rule."""
        runner.invoke(cli, [
            "--db-path", tmp_db,
            "--credentials-path", credentials_file,
            "rule", "add",
            "--profile", "production",
            "--bucket", "my-bucket",
            "--prefix", "logs/",
            "--retention-days", "30",
        ])

        result = runner.invoke(cli, [
            "--db-path", tmp_db,
            "rule", "show", "1",
        ])
        assert result.exit_code == 0
        assert "my-bucket" in result.output

    def test_rule_delete(self, runner, tmp_db, credentials_file):
        """Should soft-delete a rule."""
        runner.invoke(cli, [
            "--db-path", tmp_db,
            "--credentials-path", credentials_file,
            "rule", "add",
            "--profile", "production",
            "--bucket", "my-bucket",
            "--prefix", "logs/",
            "--retention-days", "30",
        ])

        result = runner.invoke(cli, [
            "--db-path", tmp_db,
            "rule", "delete", "1",
        ])
        assert result.exit_code == 0

    def test_rule_pause_and_resume(self, runner, tmp_db, credentials_file):
        """Should pause and resume a rule."""
        runner.invoke(cli, [
            "--db-path", tmp_db,
            "--credentials-path", credentials_file,
            "rule", "add",
            "--profile", "production",
            "--bucket", "my-bucket",
            "--prefix", "logs/",
            "--retention-days", "30",
        ])

        # Pause
        result = runner.invoke(cli, ["--db-path", tmp_db, "rule", "pause", "1"])
        assert result.exit_code == 0

        # Resume
        result = runner.invoke(cli, ["--db-path", tmp_db, "rule", "resume", "1"])
        assert result.exit_code == 0


class TestCLIConfig:
    """Test config commands."""

    def test_config_show(self, runner, tmp_db):
        """Should display current configuration."""
        result = runner.invoke(cli, ["--db-path", tmp_db, "config", "show"])
        assert result.exit_code == 0
        assert "worker_count" in result.output

    def test_config_set(self, runner, tmp_db):
        """Should set a configuration value."""
        result = runner.invoke(cli, [
            "--db-path", tmp_db,
            "config", "set", "worker_count", "5",
        ])
        assert result.exit_code == 0


class TestCLIWorker:
    """Test worker commands."""

    def test_worker_status(self, runner, tmp_db):
        """Should show worker status."""
        result = runner.invoke(cli, ["--db-path", tmp_db, "worker", "status"])
        assert result.exit_code == 0

    def test_worker_cleanup(self, runner, tmp_db):
        """Should cleanup stale workers."""
        result = runner.invoke(cli, ["--db-path", tmp_db, "worker", "cleanup"])
        assert result.exit_code == 0
