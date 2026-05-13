"""AWS Profile data model."""

from dataclasses import dataclass, field
from typing import Optional

import boto3



@dataclass
class AWSProfile:
    """Represents an AWS profile loaded from ~/.aws/credentials.

    Attributes:
        name: Profile name (e.g. 'default', 'production').
        access_key: AWS access key ID.
        secret_key: AWS secret access key.
        region: AWS region (defaults to us-east-1).
    """

    name: str
    access_key: str
    secret_key: str
    region: str = "us-east-1"
    endpoint_url: Optional[str] = None

    def get_s3_client(self) -> boto3.client:
        """Create a boto3 S3 client using this profile's credentials.

        Returns:
            A configured boto3 S3 client.
        """
        kwargs = {
            "aws_access_key_id": self.access_key,
            "aws_secret_access_key": self.secret_key,
            "region_name": self.region,
        }
        if self.endpoint_url:
            kwargs["endpoint_url"] = self.endpoint_url
        return boto3.client("s3", **kwargs)
