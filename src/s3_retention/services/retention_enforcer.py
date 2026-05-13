"""Retention enforcer service — scans and deletes expired S3 objects."""

import logging
from datetime import datetime
from typing import Dict, List

from s3_retention.models.aws_profile import AWSProfile
from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository

logger = logging.getLogger(__name__)

# S3 delete_objects API limit
_S3_DELETE_BATCH_SIZE = 1000


class RetentionEnforcer:
    """Enforces retention rules by scanning and deleting expired S3 objects.

    Args:
        profile: The AWS profile with credentials for S3 access.
        log_repo: Repository for persisting execution logs.
    """

    def __init__(
        self,
        profile: AWSProfile,
        log_repo: ExecutionLogRepository,
    ) -> None:
        self._profile = profile
        self._log_repo = log_repo

    def enforce(
        self,
        rule: RetentionRule,
        worker_id: str,
        dry_run: bool = False,
    ) -> ExecutionLog:
        """Enforce a retention rule — scan and delete expired objects.

        Args:
            rule: The retention rule to enforce.
            worker_id: UUID of the worker processing this rule.
            dry_run: If True, scan but don't actually delete objects.

        Returns:
            An ExecutionLog with the results.
        """
        log = ExecutionLog(
            rule_id=rule.id,
            worker_id=worker_id,
            started_at=datetime.utcnow(),
        )
        log_id = self._log_repo.add(log)
        log.id = log_id

        try:
            s3_client = self._profile.get_s3_client()

            # 1. List expired objects
            expired_objects = self._list_expired_objects(rule, s3_client)
            log.objects_scanned = len(expired_objects)

            logger.info(
                "Rule %d [%s/%s]: found %d expired objects (dry_run=%s)",
                rule.id, rule.bucket, rule.prefix,
                len(expired_objects), dry_run,
            )

            # 2. Delete expired objects (unless dry run)
            if expired_objects and not dry_run:
                deleted_count = self._delete_objects(
                    rule.bucket, expired_objects, s3_client
                )
                log.objects_deleted = deleted_count
                logger.info(
                    "Rule %d: deleted %d objects", rule.id, deleted_count
                )

            log.status = "completed"
            log.finished_at = datetime.utcnow()

        except Exception as e:
            log.status = "failed"
            log.error_message = str(e)
            log.finished_at = datetime.utcnow()
            logger.error("Rule %d enforcement failed: %s", rule.id, e)

        # Persist final state
        self._log_repo.update(log)
        return log

    def _list_expired_objects(
        self,
        rule: RetentionRule,
        s3_client,
    ) -> List[Dict]:
        """List all objects under the rule's prefix that are expired.

        Handles S3 pagination for large buckets.

        Args:
            rule: The retention rule with prefix and retention_days.
            s3_client: A boto3 S3 client.

        Returns:
            A list of expired object dicts with 'Key' fields.
        """
        expired = []
        continuation_token = None

        while True:
            kwargs = {
                "Bucket": rule.bucket,
                "Prefix": rule.prefix,
            }
            if continuation_token:
                kwargs["ContinuationToken"] = continuation_token

            response = s3_client.list_objects_v2(**kwargs)

            for obj in response.get("Contents", []):
                if rule.is_expired(obj["LastModified"]):
                    expired.append({"Key": obj["Key"]})

            if not response.get("IsTruncated", False):
                break

            continuation_token = response.get("NextContinuationToken")

        return expired

    def _delete_objects(
        self,
        bucket: str,
        objects: List[Dict],
        s3_client,
    ) -> int:
        """Delete a list of S3 objects in batches.

        S3 delete_objects supports up to 1000 objects per call.

        Args:
            bucket: The S3 bucket name.
            objects: A list of dicts with 'Key' fields.
            s3_client: A boto3 S3 client.

        Returns:
            The total number of objects successfully deleted.
        """
        if not objects:
            return 0

        total_deleted = 0

        for i in range(0, len(objects), _S3_DELETE_BATCH_SIZE):
            batch = objects[i:i + _S3_DELETE_BATCH_SIZE]
            response = s3_client.delete_objects(
                Bucket=bucket,
                Delete={"Objects": batch, "Quiet": True},
            )
            deleted = response.get("Deleted", [])
            total_deleted += len(deleted)

        return total_deleted
