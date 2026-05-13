"""Shared test fixtures for S3 Retention Manager tests."""

import os
import tempfile

import pytest

from s3_retention.database import Database


@pytest.fixture
def tmp_db_path():
    """Create a temporary database file path."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield os.path.join(tmpdir, "test_retention.db")


@pytest.fixture
def db(tmp_db_path):
    """Create and initialize a test database."""
    database = Database(tmp_db_path)
    database.connect()
    database.init_schema()
    yield database
    database.close()
