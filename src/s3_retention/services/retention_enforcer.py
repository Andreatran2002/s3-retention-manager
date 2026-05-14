"""Retention enforcer service — scans and deletes expired S3 objects."""

import logging
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from s3_retention.models.aws_profile import AWSProfile
from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository

logger = logging.getLogger(__name__)

# S3 delete_objects API limit
_S3_DELETE_BATCH_SIZE = 1000

# Callback type: (event, data) where event is 'scan_page', 'scan_done', 'delete_batch', 'done', 'error'
ProgressCallback = Optional[Callable[[str, dict], None]]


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
        on_progress: ProgressCallback = None,
        max_scan_limit: int = 100000,
    ) -> ExecutionLog:
        """Enforce a retention rule — scan and delete expired objects.

        Args:
            rule: The retention rule to enforce.
            worker_id: UUID of the worker processing this rule.
            dry_run: If True, scan but don't actually delete objects.
            on_progress: Optional callback for progress updates.
            max_scan_limit: Limit to prevent infinite scanning.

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

        def _emit(event: str, data: dict = None):
            data = data or {}
            
            # Real-time database updates for long-running rules
            needs_db_update = False
            if event == "scan_page":
                new_scanned = data.get("scanned", log.objects_scanned)
                if new_scanned - log.objects_scanned >= 5000: # Update every 5k
                    log.objects_scanned = new_scanned
                    needs_db_update = True
            elif event == "delete_batch":
                log.objects_deleted = data.get("deleted", log.objects_deleted)
                needs_db_update = True
                
            if needs_db_update:
                self._log_repo.update(log)
                
            if on_progress:
                data["worker_id"] = worker_id
                on_progress(event, data)

        try:
            s3_client = self._profile.get_s3_client()

            # 1. List expired objects (one chunk)
            _emit("scan_start", {"rule": rule})

            expired_batch, next_token, total_scanned = self._list_expired_objects_chunk(
                rule, s3_client, _emit, max_scan_limit=max_scan_limit
            )
            rule.continuation_token = next_token

            _emit("scan_done", {
                "rule": rule,
                "expired_count": len(expired_batch),
            })

            log.objects_scanned = total_scanned
            
            if not dry_run and expired_batch:
                deleted_count = self._delete_objects(
                    rule.bucket, expired_batch, s3_client, _emit
                )
                logger.info(
                    "Rule %d: deleted %d objects from chunk", rule.id, deleted_count
                )

            logger.info(
                "Rule %d [%s/%s]: chunk found %d expired objects (dry_run=%s)",
                rule.id, rule.bucket, rule.prefix,
                len(expired_batch), dry_run,
            )

            log.status = "completed"
            log.finished_at = datetime.utcnow()
            _emit("chunk_done", {
                "rule": rule,
                "scanned": log.objects_scanned,
                "deleted": log.objects_deleted,
            })

        except Exception as e:
            log.status = "failed"
            log.error_message = str(e)
            log.finished_at = datetime.utcnow()
            _emit("error", {"rule": rule, "error": str(e)})
            logger.error("Rule %d enforcement failed: %s", rule.id, e)

        # Persist final state
        self._log_repo.update(log)
        return log

    def _list_expired_objects_chunk(
        self,
        rule: RetentionRule,
        s3_client,
        emit: Callable = None,
        max_scan_limit: int = 100000,
    ) -> tuple[list[dict], str | None, int]:
        """List expired objects up to a scan limit.
        
        Scans up to `max_scan_limit` objects, then returns the expired objects
        found and the continuation token to resume scanning in the next execution.

        Args:
            rule: The retention rule (with continuation_token if resuming).
            s3_client: A boto3 S3 client.
            emit: Optional progress callback.
            max_scan_limit: Maximum objects to scan in this chunk.

        Returns:
            A tuple of (expired_objects, next_continuation_token, total_scanned).
        """
        expired = []
        total_scanned = 0
        total_expired = 0
        continuation_token = rule.continuation_token

        while True:
            kwargs = {
                "Bucket": rule.bucket,
                "Prefix": rule.prefix,
            }
            if continuation_token:
                kwargs["ContinuationToken"] = continuation_token

            response = s3_client.list_objects_v2(**kwargs)

            page_objects = response.get("Contents", [])
            total_scanned += len(page_objects)

            for obj in page_objects:
                if rule.is_expired(obj["LastModified"]):
                    expired.append({"Key": obj["Key"]})
                    total_expired += 1

            if emit:
                emit("scan_page", {
                    "rule": rule,
                    "scanned": total_scanned,
                    "expired_so_far": total_expired,
                })

            continuation_token = response.get("NextContinuationToken")

            if total_scanned >= max_scan_limit:
                break

            if not response.get("IsTruncated", False):
                break

        return expired, continuation_token, total_scanned

    def _delete_objects(
        self,
        bucket: str,
        objects: List[Dict],
        s3_client,
        emit: Callable = None,
    ) -> int:
        """Delete a list of S3 objects in batches.

        S3 delete_objects supports up to 1000 objects per call.
        Uses Quiet=False so the response includes the Deleted list
        for accurate counting.

        Args:
            bucket: The S3 bucket name.
            objects: A list of dicts with 'Key' fields.
            s3_client: A boto3 S3 client.
            emit: Optional progress callback.

        Returns:
            The total number of objects successfully deleted.
        """
        if not objects:
            return 0

        total_deleted = 0
        total_objects = len(objects)

        for i in range(0, total_objects, _S3_DELETE_BATCH_SIZE):
            batch = objects[i:i + _S3_DELETE_BATCH_SIZE]
            response = s3_client.delete_objects(
                Bucket=bucket,
                Delete={"Objects": batch, "Quiet": False},
            )
            # With Quiet=False, successfully deleted keys are in "Deleted"
            deleted = response.get("Deleted", [])
            errors = response.get("Errors", [])
            total_deleted += len(deleted)

            if errors:
                for err in errors[:3]:  # Log first 3 errors
                    logger.warning(
                        "Delete error: %s — %s",
                        err.get("Key"), err.get("Message"),
                    )

            if emit:
                emit("delete_batch", {
                    "deleted": total_deleted,
                    "total": total_objects,
                })

        return total_deleted
