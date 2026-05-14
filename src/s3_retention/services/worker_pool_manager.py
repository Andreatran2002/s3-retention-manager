"""Worker pool manager — orchestrates concurrent retention enforcement."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional
from uuid import uuid4

from s3_retention.database import Database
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
        db_path: str = "./data/retention.db",
    ) -> None:
        self._worker_count = worker_count
        self._rule_repo = rule_repo
        self._worker_repo = worker_repo
        self._log_repo = log_repo
        self._profile_loader = profile_loader
        self._db_path = db_path

    def can_start(self) -> bool:
        """Check if new workers can be started.

        Returns:
            True if active workers < worker_count.
        """
        active = self._worker_repo.count_active()
        return active < self._worker_count

    def run(self, dry_run: bool = False, on_progress=None, max_scan_limit: int = 100000, rule_id: Optional[int] = None) -> WorkerPoolResult:
        """Run retention enforcement across all active rules.

        1. Cleanup stale workers
        2. Check concurrency guard
        3. Fetch active rules
        4. Process rules with ThreadPoolExecutor
        5. Cleanup workers on completion

        Args:
            dry_run: If True, scan but don't delete objects.
            on_progress: Optional callback (event, data) for progress updates.
            max_scan_limit: Maximum number of objects to scan per rule.
            rule_id: If provided, only run this specific rule (bypasses 24h skip logic).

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
        if rule_id is not None:
            rule = self._rule_repo.get(rule_id)
            if not rule or rule.status != "active":
                logger.info(f"Rule {rule_id} not found or not active")
                return WorkerPoolResult(skipped=False, rules_processed=0)
            rules = [rule]
        else:
            all_rules = self._rule_repo.list_active()
            rules = []
            now = datetime.utcnow()

            for r in all_rules:
                latest_log = self._log_repo.get_latest_by_rule(r.id)
                # Only skip if the last run was successful (or at least didn't fail)
                # and it happened less than 24 hours ago.
                if latest_log and latest_log.status != "failed":
                    # Ensure latest_log.started_at is tz-naive for comparison
                    started_at = latest_log.started_at
                    if started_at.tzinfo is not None:
                        started_at = started_at.replace(tzinfo=None)

                    if now - started_at < timedelta(days=1):
                        logger.debug("Skipping rule %d (run < 1 day ago at %s)", r.id, started_at)
                        continue
                rules.append(r)

        if not rules:
            logger.info("No active retention rules to process (or all recently run)")
            return WorkerPoolResult(skipped=False, rules_processed=0)

        # 4. Process rules with thread pool
        result = WorkerPoolResult(skipped=False)
        processed_rule_ids = set()

        from concurrent.futures import FIRST_COMPLETED, wait

        with ThreadPoolExecutor(max_workers=available_slots) as pool:
            futures = {}
            for rule in rules:
                worker_id = str(uuid4())
                self._worker_repo.register(ActiveWorker(
                    worker_id=worker_id,
                    pid=os.getpid(),
                    started_at=datetime.utcnow(),
                ))
                future = pool.submit(
                    self._process_rule, rule, worker_id, dry_run,
                    on_progress=on_progress, max_scan_limit=max_scan_limit,
                )
                futures[future] = (worker_id, rule)

            while futures:
                done, not_done = wait(futures.keys(), return_when=FIRST_COMPLETED)
                for future in done:
                    worker_id, rule = futures.pop(future)
                    try:
                        log = future.result()
                        processed_rule_ids.add(rule.id)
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

                    # Re-fetch rule to check if it has a continuation token for the next chunk
                    updated_rule = self._rule_repo.get(rule.id)
                    if updated_rule and updated_rule.continuation_token and updated_rule.status == "active":
                        # Resubmit for the next chunk!
                        new_worker_id = str(uuid4())
                        self._worker_repo.register(ActiveWorker(
                            worker_id=new_worker_id, pid=os.getpid(), started_at=datetime.utcnow()
                        ))
                        new_future = pool.submit(
                            self._process_rule, updated_rule, new_worker_id, dry_run,
                            on_progress=on_progress, max_scan_limit=max_scan_limit,
                        )
                        futures[new_future] = (new_worker_id, updated_rule)
                    else:
                        if on_progress and updated_rule:
                            on_progress("done", {"rule": updated_rule})

        result.rules_processed = len(processed_rule_ids)
        return result

    def _process_rule(
        self,
        rule: RetentionRule,
        worker_id: str,
        dry_run: bool,
        on_progress=None,
        max_scan_limit: int = 100000,
    ) -> ExecutionLog:
        """Process a single retention rule.

        Each worker thread gets its own DB connection to avoid SQLite
        thread-safety issues.

        Args:
            rule: The retention rule to enforce.
            worker_id: UUID of the worker.
            dry_run: Whether this is a dry run.
            on_progress: Optional progress callback.
            max_scan_limit: Limit to prevent infinite scanning.

        Returns:
            The ExecutionLog from enforcement.
        """
        # Create a thread-local DB connection
        thread_db = Database(self._db_path)
        thread_db.connect()
        thread_db.init_schema()

        try:
            thread_log_repo = ExecutionLogRepository(thread_db)
            thread_rule_repo = RuleRepository(thread_db)
            profile = self._profile_loader.load_profile(rule.profile_name)
            enforcer = RetentionEnforcer(
                profile=profile,
                log_repo=thread_log_repo,
            )
            log = enforcer.enforce(
                rule, worker_id=worker_id, dry_run=dry_run,
                on_progress=on_progress, max_scan_limit=max_scan_limit,
            )
            
            # Persist the continuation_token update
            thread_rule_repo.update(rule)
            return log
        finally:
            thread_db.close()
