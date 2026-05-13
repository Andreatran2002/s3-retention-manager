# Concurrency Model

## Overview

S3 Retention Manager uses `concurrent.futures.ThreadPoolExecutor` for parallel rule processing. Threading is chosen because the workload is I/O-bound (S3 API calls), where threads can efficiently overlap network wait times.

## Worker Pool Architecture

```mermaid
graph LR
    subgraph "WorkerPoolManager"
        GUARD["Concurrency Guard"]
        POOL["ThreadPoolExecutor<br/>(max_workers=N)"]
    end

    subgraph "Workers"
        W1["Worker 1<br/>Rule: logs/nginx/"]
        W2["Worker 2<br/>Rule: tmp/staging/"]
        W3["Worker 3<br/>Rule: raw/events/"]
    end

    GUARD -->|"available_slots > 0"| POOL
    POOL --> W1
    POOL --> W2
    POOL --> W3

    W1 -->|S3 API| S3["AWS S3"]
    W2 -->|S3 API| S3
    W3 -->|S3 API| S3
```

## Concurrency Guard Logic

The concurrency guard prevents over-scheduling when workers are already running. This is critical for cron-based execution where the scheduler doesn't know if previous runs have completed.

### Flow

```mermaid
flowchart TD
    START["Cron triggers: s3-retention run --worker-count 3"]
    CLEANUP["Cleanup stale workers<br/>(process no longer exists)"]
    COUNT["Count active workers in DB"]
    CHECK{{"active_workers < worker_count?"}}
    CALC["available_slots = worker_count - active_workers"]
    FETCH["Fetch active retention rules"]
    REGISTER["Register workers in DB"]
    EXEC["Execute with ThreadPoolExecutor<br/>(max_workers=available_slots)"]
    DONE["Unregister workers from DB"]
    SKIP["Skip execution<br/>Log: 'worker_count reached'"]

    START --> CLEANUP
    CLEANUP --> COUNT
    COUNT --> CHECK
    CHECK -->|Yes| CALC
    CHECK -->|No| SKIP
    CALC --> FETCH
    FETCH --> REGISTER
    REGISTER --> EXEC
    EXEC --> DONE
```

### Pseudocode

```python
def run(worker_count: int, dry_run: bool = False):
    # 1. Cleanup stale workers (process no longer exists)
    worker_repo.cleanup_stale(timeout_seconds=3600)
    
    # 2. Check current active workers
    active = worker_repo.count_active()
    available_slots = worker_count - active
    
    if available_slots <= 0:
        logger.info(f"Skipping: {active}/{worker_count} workers running")
        return SkippedResult(active=active, max=worker_count)
    
    # 3. Get pending rules
    rules = rule_repo.list_active()
    if not rules:
        logger.info("No active rules to process")
        return EmptyResult()
    
    # 4. Register this run and start workers
    results = []
    with ThreadPoolExecutor(max_workers=available_slots) as pool:
        futures = {}
        for rule in rules:
            worker_id = str(uuid4())
            worker_repo.register(ActiveWorker(
                worker_id=worker_id,
                pid=os.getpid(),
                started_at=datetime.utcnow()
            ))
            future = pool.submit(process_rule, rule, worker_id, dry_run)
            futures[future] = worker_id
        
        for future in as_completed(futures):
            worker_id = futures[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                logger.error(f"Worker {worker_id} failed: {e}")
            finally:
                worker_repo.unregister(worker_id)
    
    return CompletedResult(results=results)
```

## Stale Worker Detection

Workers can become stale if a process crashes without cleanup. The `cleanup_stale` method handles this:

1. Query all active workers from DB
2. For each worker, check if `pid` is still running (`os.kill(pid, 0)`)
3. If process doesn't exist → remove worker from DB
4. Also remove workers older than `timeout_seconds` as a safety net

```python
def cleanup_stale(self, timeout_seconds: int = 3600):
    workers = self.list_active()
    for worker in workers:
        is_stale = False
        
        # Check if process still exists
        try:
            os.kill(worker.pid, 0)
        except OSError:
            is_stale = True
        
        # Check timeout
        age = (datetime.utcnow() - worker.started_at).total_seconds()
        if age > timeout_seconds:
            is_stale = True
        
        if is_stale:
            self.unregister(worker.worker_id)
```

## Thread Safety

- **SQLite**: Each thread uses its own database connection (SQLite supports this with `check_same_thread=False` but we prefer separate connections per thread)
- **Worker registration**: Uses database-level locking (SQLite's built-in write lock)
- **S3 clients**: Each worker creates its own boto3 S3 client (boto3 clients are not thread-safe)
