"""AWS Profile Loader — reads profiles from ~/.aws/credentials."""

import configparser
import os
from typing import List, Optional

from s3_retention.models.aws_profile import AWSProfile

_DEFAULT_CREDENTIALS_PATH = os.path.expanduser("~/.aws/credentials")
_DEFAULT_CONFIG_PATH = os.path.expanduser("~/.aws/config")


class ProfileLoader:
    """Loads AWS profiles from the credentials and config files.

    Args:
        credentials_path: Path to the AWS credentials file.
            Defaults to ``~/.aws/credentials``.
        config_path: Optional path to the AWS config file.
            Used to resolve regions. Defaults to ``~/.aws/config``.
    """

    def __init__(
        self,
        credentials_path: str = _DEFAULT_CREDENTIALS_PATH,
        config_path: Optional[str] = None,
    ) -> None:
        self._credentials_path = credentials_path
        self._config_path = config_path or _DEFAULT_CONFIG_PATH

    def list_profiles(self) -> List[str]:
        """List all available profile names.

        Returns:
            A list of profile section names from the credentials file.

        Raises:
            FileNotFoundError: If the credentials file does not exist.
        """
        if not os.path.exists(self._credentials_path):
            raise FileNotFoundError(
                f"AWS credentials file not found: {self._credentials_path}"
            )

        parser = configparser.ConfigParser()
        parser.read(self._credentials_path)
        return parser.sections()

    def load_profile(self, name: str) -> AWSProfile:
        """Load a specific AWS profile by name.

        Args:
            name: The profile section name (e.g. ``default``, ``production``).

        Returns:
            An AWSProfile with credentials and region.

        Raises:
            FileNotFoundError: If the credentials file does not exist.
            ValueError: If the profile name is not found.
        """
        if not os.path.exists(self._credentials_path):
            raise FileNotFoundError(
                f"AWS credentials file not found: {self._credentials_path}"
            )

        cred_parser = configparser.ConfigParser()
        cred_parser.read(self._credentials_path)

        if name not in cred_parser.sections():
            raise ValueError(
                f"Profile '{name}' not found in {self._credentials_path}. "
                f"Available profiles: {cred_parser.sections()}"
            )

        section = cred_parser[name]
        access_key = section.get("aws_access_key_id", "")
        secret_key = section.get("aws_secret_access_key", "")
        endpoint_url = section.get("endpoint_url")

        # Resolve region: credentials file > config file > default
        region = section.get("region")

        if not region:
            region = self._get_region_from_config(name)

        if not region:
            region = "us-east-1"

        # Resolve endpoint_url from config if not in credentials
        if not endpoint_url:
            endpoint_url = self._get_endpoint_from_config(name)

        return AWSProfile(
            name=name,
            access_key=access_key,
            secret_key=secret_key,
            region=region,
            endpoint_url=endpoint_url,
        )

    def _get_region_from_config(self, profile_name: str) -> Optional[str]:
        """Try to get region from the AWS config file.

        The config file uses ``[profile <name>]`` sections for named profiles
        and ``[default]`` for the default profile.
        """
        if not os.path.exists(self._config_path):
            return None

        config_parser = configparser.ConfigParser()
        config_parser.read(self._config_path)

        # Config file uses "profile <name>" for named profiles
        section_name = (
            "default" if profile_name == "default" else f"profile {profile_name}"
        )

        if section_name in config_parser.sections() or (
            profile_name == "default" and "default" in config_parser
        ):
            try:
                return config_parser[section_name].get("region")
            except KeyError:
                return None

        return None

    def _get_endpoint_from_config(self, profile_name: str) -> Optional[str]:
        """Try to get endpoint_url from the AWS config file."""
        if not os.path.exists(self._config_path):
            return None

        config_parser = configparser.ConfigParser()
        config_parser.read(self._config_path)

        section_name = (
            "default" if profile_name == "default" else f"profile {profile_name}"
        )

        if section_name in config_parser.sections() or (
            profile_name == "default" and "default" in config_parser
        ):
            try:
                return config_parser[section_name].get("endpoint_url")
            except KeyError:
                return None

        return None
