"""Worker pool manager — orchestrates concurrent retention enforcement."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional
from uuid import uuid4

from s3_retention.models.active_worker import ActiveWorker
from s3_retention.models.execution_log import ExecutionLog
from s3_retention.models.retention_rule import RetentionRule
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository
from s3_retention.repositories.rule_repository import RuleRepository
from s3_retention.repositories.worker_repository import WorkerRepository
from s3_retention.services.profile_loader import ProfileLoader
from s3_retention.services.retention_enforcer import RetentionEnforcer

logger = logging.getLogger(__name__)


@dataclass
class WorkerPoolResult:
    """Result of a worker pool run.

    Attributes:
        skipped: Whether the run was skipped due to concurrency limit.
        reason: Reason for skipping (if skipped).
        rules_processed: Number of rules that were processed.
        total_deleted: Total number of S3 objects deleted.
        errors: List of error messages from failed rules.
    """

    skipped: bool = False
    reason: Optional[str] = None
    rules_processed: int = 0
    total_deleted: int = 0
    errors: List[str] = field(default_factory=list)


class WorkerPoolManager:
    """Manages a pool of workers for concurrent retention enforcement.

    Implements concurrency guard logic: if active workers >= worker_count,
    new runs are skipped.

    Args:
        worker_count: Maximum number of concurrent workers.
        rule_repo: Repository for retention rules.
        worker_repo: Repository for active worker tracking.
        log_repo: Repository for execution logs.
        profile_loader: Loader for AWS profiles.
    """

    def __init__(
        self,
        worker_count: int,
        rule_repo: RuleRepository,
        worker_repo: WorkerRepository,
        log_repo: ExecutionLogRepository,
        profile_loader: ProfileLoader,
    ) -> None:
        self._worker_count = worker_count
        self._rule_repo = rule_repo
        self._worker_repo = worker_repo
        self._log_repo = log_repo
        self._profile_loader = profile_loader

    def can_start(self) -> bool:
        """Check if new workers can be started.

        Returns:
            True if active workers < worker_count.
        """
        active = self._worker_repo.count_active()
        return active < self._worker_count

    def run(self, dry_run: bool = False) -> WorkerPoolResult:
        """Run retention enforcement across all active rules.

        1. Cleanup stale workers
        2. Check concurrency guard
        3. Fetch active rules
        4. Process rules with ThreadPoolExecutor
        5. Cleanup workers on completion

        Args:
            dry_run: If True, scan but don't delete objects.

        Returns:
            A WorkerPoolResult with run details.
        """
        # 1. Cleanup stale workers
        self._worker_repo.cleanup_stale(timeout_seconds=3600)

        # 2. Check concurrency guard
        active = self._worker_repo.count_active()
        available_slots = self._worker_count - active

        if available_slots <= 0:
            logger.info(
                "Skipping run: %d/%d workers already active",
                active, self._worker_count,
            )
            return WorkerPoolResult(
                skipped=True,
                reason="worker_count reached",
            )

        # 3. Fetch active rules
        rules = self._rule_repo.list_active()
        if not rules:
            logger.info("No active retention rules to process")
            return WorkerPoolResult(skipped=False, rules_processed=0)

        # 4. Process rules with thread pool
        result = WorkerPoolResult(skipped=False)
        worker_ids = []

        with ThreadPoolExecutor(max_workers=available_slots) as pool:
            futures = {}
            for rule in rules:
                worker_id = str(uuid4())
                worker_ids.append(worker_id)

                # Register worker
                self._worker_repo.register(ActiveWorker(
                    worker_id=worker_id,
                    pid=os.getpid(),
                    started_at=datetime.utcnow(),
                ))

                future = pool.submit(
                    self._process_rule, rule, worker_id, dry_run
                )
                futures[future] = (worker_id, rule)

            for future in as_completed(futures):
                worker_id, rule = futures[future]
                try:
                    log = future.result()
                    result.rules_processed += 1
                    result.total_deleted += log.objects_deleted
                    if log.status == "failed":
                        result.errors.append(
                            f"Rule {rule.id} ({rule.bucket}/{rule.prefix}): {log.error_message}"
                        )
                except Exception as e:
                    logger.error("Worker %s crashed: %s", worker_id, e)
                    result.errors.append(f"Worker {worker_id}: {str(e)}")
                finally:
                    self._worker_repo.unregister(worker_id)

        return result

    def _process_rule(
        self,
        rule: RetentionRule,
        worker_id: str,
        dry_run: bool,
    ) -> ExecutionLog:
        """Process a single retention rule.

        Args:
            rule: The retention rule to enforce.
            worker_id: UUID of the worker.
            dry_run: Whether this is a dry run.

        Returns:
            The ExecutionLog from enforcement.
        """
        profile = self._profile_loader.load_profile(rule.profile_name)
        enforcer = RetentionEnforcer(
            profile=profile,
            log_repo=self._log_repo,
        )
        return enforcer.enforce(rule, worker_id=worker_id, dry_run=dry_run)
