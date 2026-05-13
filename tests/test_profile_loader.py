"""Tests for ProfileLoader — Phase 4 TDD."""

import os
import tempfile

import pytest

from s3_retention.services.profile_loader import ProfileLoader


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

[staging]
aws_access_key_id = AKIAIOSFODNN7STAGING
aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYSTAGING
region = us-west-2
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".credentials", delete=False) as f:
        f.write(content)
        f.flush()
        yield f.name
    os.unlink(f.name)


@pytest.fixture
def config_file():
    """Create a temporary AWS config file."""
    content = """[default]
region = us-east-1

[profile production]
region = ap-southeast-1

[profile staging]
region = us-west-2
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".config", delete=False) as f:
        f.write(content)
        f.flush()
        yield f.name
    os.unlink(f.name)


class TestProfileLoaderListProfiles:
    """Test listing available profiles."""

    def test_list_profiles_returns_all_names(self, credentials_file):
        """Should return all profile section names."""
        loader = ProfileLoader(credentials_path=credentials_file)
        profiles = loader.list_profiles()
        assert set(profiles) == {"default", "production", "staging"}

    def test_list_profiles_empty_file(self, tmp_path):
        """Should return empty list for an empty credentials file."""
        empty_file = tmp_path / "credentials"
        empty_file.write_text("")
        loader = ProfileLoader(credentials_path=str(empty_file))
        assert loader.list_profiles() == []

    def test_list_profiles_file_not_found(self):
        """Should raise FileNotFoundError for missing credentials file."""
        loader = ProfileLoader(credentials_path="/nonexistent/path")
        with pytest.raises(FileNotFoundError):
            loader.list_profiles()


class TestProfileLoaderLoadProfile:
    """Test loading a specific profile."""

    def test_load_default_profile(self, credentials_file):
        """Should load the default profile correctly."""
        loader = ProfileLoader(credentials_path=credentials_file)
        profile = loader.load_profile("default")
        assert profile.name == "default"
        assert profile.access_key == "AKIAIOSFODNN7DEFAULT"
        assert profile.secret_key == "wJalrXUtnFEMI/K7MDENG/bPxRfiCYDEFAULT"

    def test_load_named_profile_with_region(self, credentials_file):
        """Should load a named profile with its region."""
        loader = ProfileLoader(credentials_path=credentials_file)
        profile = loader.load_profile("production")
        assert profile.name == "production"
        assert profile.access_key == "AKIAIOSFODNN7PROD"
        assert profile.region == "ap-southeast-1"

    def test_load_profile_default_region(self, credentials_file, tmp_path):
        """Profile without region should default to us-east-1."""
        loader = ProfileLoader(
            credentials_path=credentials_file,
            config_path=str(tmp_path / "nonexistent_config"),
        )
        profile = loader.load_profile("default")
        assert profile.region == "us-east-1"

    def test_load_nonexistent_profile_raises(self, credentials_file):
        """Should raise ValueError for a profile that doesn't exist."""
        loader = ProfileLoader(credentials_path=credentials_file)
        with pytest.raises(ValueError, match="not found"):
            loader.load_profile("nonexistent")

    def test_load_profile_with_config_region(self, credentials_file, config_file):
        """Should use region from config file if not in credentials."""
        loader = ProfileLoader(
            credentials_path=credentials_file,
            config_path=config_file,
        )
        profile = loader.load_profile("production")
        assert profile.region == "ap-southeast-1"
