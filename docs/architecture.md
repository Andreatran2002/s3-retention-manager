# Architecture

## System Diagram

```mermaid
graph TB
    subgraph "S3 Retention Manager"
        CLI["CLI Interface<br/>(click)"]
        CONFIG["Config Manager"]
        PROFILE["AWS Profile Loader"]
        RULE["Retention Rule Manager"]
        SCHEDULER["Scheduler / Cron Entry"]
        WORKER["Worker Pool Manager"]
        ENFORCER["Retention Enforcer"]
        DB["SQLite Database<br/>(./data/retention.db)"]
    end

    subgraph "External"
        AWS_CRED["~/.aws/credentials"]
        S3["AWS S3 Buckets"]
        CRON["System Crontab"]
    end

    CLI --> CONFIG
    CLI --> PROFILE
    CLI --> RULE
    CLI --> SCHEDULER
    CLI --> WORKER

    PROFILE --> AWS_CRED
    CONFIG --> DB
    RULE --> DB
    WORKER --> ENFORCER
    ENFORCER --> S3
    ENFORCER --> DB
    SCHEDULER --> CRON
    WORKER --> DB

    style CLI fill:#6366f1,color:#fff
    style DB fill:#f59e0b,color:#000
    style S3 fill:#10b981,color:#fff
    style AWS_CRED fill:#8b5cf6,color:#fff
```

## Sequence Diagram — Add Retention Rule

```mermaid
sequenceDiagram
    actor User
    participant CLI
    participant ProfileLoader
    participant RuleManager
    participant DB as SQLite

    User->>CLI: add-rule --profile prod --bucket my-bucket --prefix logs/ --retention-days 30
    CLI->>ProfileLoader: load_profile("prod")
    ProfileLoader->>ProfileLoader: Parse ~/.aws/credentials
    ProfileLoader-->>CLI: AWSProfile(access_key, secret_key, region)
    CLI->>RuleManager: add_rule(profile, bucket, prefix, retention_days)
    RuleManager->>DB: INSERT INTO retention_rules (...)
    DB-->>RuleManager: OK
    RuleManager-->>CLI: Rule created (id=1)
    CLI-->>User: ✅ Retention rule added: logs/ → 30 days
```

## Sequence Diagram — Run Retention Enforcement

```mermaid
sequenceDiagram
    actor Cron as Cron / User
    participant CLI
    participant WorkerMgr as Worker Pool Manager
    participant DB as SQLite
    participant Worker as Worker Thread
    participant Enforcer as Retention Enforcer
    participant S3 as AWS S3

    Cron->>CLI: run --worker-count 3
    CLI->>WorkerMgr: start(worker_count=3)
    WorkerMgr->>DB: SELECT COUNT(*) FROM active_workers
    DB-->>WorkerMgr: running=1

    alt running < worker_count
        WorkerMgr->>DB: SELECT * FROM retention_rules WHERE status='active'
        DB-->>WorkerMgr: [Rule1, Rule2, Rule3, Rule4]
        WorkerMgr->>DB: INSERT INTO active_workers (pid, started_at)

        par Worker 1
            WorkerMgr->>Worker: process(Rule1)
            Worker->>Enforcer: enforce(Rule1)
            Enforcer->>S3: list_objects_v2(prefix="logs/")
            S3-->>Enforcer: [obj1, obj2, obj3]
            Enforcer->>Enforcer: filter(expired objects)
            Enforcer->>S3: delete_objects([obj1, obj2])
            S3-->>Enforcer: Deleted 2 objects
            Enforcer->>DB: INSERT INTO execution_logs (...)
        and Worker 2
            WorkerMgr->>Worker: process(Rule2)
            Worker->>Enforcer: enforce(Rule2)
            Note over Worker,S3: Same flow as Worker 1
        end

        WorkerMgr->>DB: DELETE FROM active_workers WHERE pid=...
        WorkerMgr-->>CLI: ✅ Completed: 4 rules processed
    else running >= worker_count
        WorkerMgr-->>CLI: ⏭️ Skipped: worker_count reached (3/3 running)
    end
```

## UML Class Diagram

```mermaid
classDiagram
    class AWSProfile {
        +str name
        +str access_key
        +str secret_key
        +str region
        +get_s3_client() boto3.Client
    }

    class ProfileLoader {
        -str credentials_path
        +list_profiles() List~str~
        +load_profile(name: str) AWSProfile
    }

    class RetentionRule {
        +int id
        +str profile_name
        +str bucket
        +str prefix
        +int retention_days
        +str status
        +datetime created_at
        +datetime updated_at
        +is_expired(obj_last_modified: datetime) bool
    }

    class RuleRepository {
        -Database db
        +add(rule: RetentionRule) int
        +get(rule_id: int) RetentionRule
        +list_all() List~RetentionRule~
        +list_active() List~RetentionRule~
        +update(rule: RetentionRule) void
        +delete(rule_id: int) void
    }

    class ExecutionLog {
        +int id
        +int rule_id
        +str worker_id
        +datetime started_at
        +datetime finished_at
        +int objects_scanned
        +int objects_deleted
        +str status
        +str error_message
    }

    class ExecutionLogRepository {
        -Database db
        +add(log: ExecutionLog) int
        +get_by_rule(rule_id: int) List~ExecutionLog~
        +get_recent(limit: int) List~ExecutionLog~
    }

    class ActiveWorker {
        +str worker_id
        +int pid
        +datetime started_at
    }

    class WorkerRepository {
        -Database db
        +register(worker: ActiveWorker) void
        +unregister(worker_id: str) void
        +count_active() int
        +list_active() List~ActiveWorker~
        +cleanup_stale(timeout_seconds: int) void
    }

    class RetentionEnforcer {
        -AWSProfile profile
        -RuleRepository rule_repo
        -ExecutionLogRepository log_repo
        +enforce(rule: RetentionRule) ExecutionLog
        -_list_expired_objects(rule: RetentionRule) List~S3Object~
        -_delete_objects(bucket: str, objects: List) int
    }

    class WorkerPoolManager {
        -int worker_count
        -WorkerRepository worker_repo
        -RuleRepository rule_repo
        -ProfileLoader profile_loader
        -RetentionEnforcer enforcer
        +can_start() bool
        +run() WorkerPoolResult
        -_process_rule(rule: RetentionRule) void
    }

    class Database {
        -str db_path
        -Connection conn
        +connect() void
        +close() void
        +execute(sql: str, params: tuple) Cursor
        +init_schema() void
    }

    class Config {
        +int worker_count
        +str db_path
        +int stale_worker_timeout
        +load_from_file(path: str)$ Config
        +save_to_file(path: str) void
    }

    ProfileLoader --> AWSProfile : creates
    RuleRepository --> RetentionRule : manages
    ExecutionLogRepository --> ExecutionLog : manages
    WorkerRepository --> ActiveWorker : manages
    RetentionEnforcer --> AWSProfile : uses
    RetentionEnforcer --> RuleRepository : reads
    RetentionEnforcer --> ExecutionLogRepository : writes
    WorkerPoolManager --> WorkerRepository : manages
    WorkerPoolManager --> RuleRepository : reads
    WorkerPoolManager --> ProfileLoader : uses
    WorkerPoolManager --> RetentionEnforcer : delegates
    RuleRepository --> Database : uses
    ExecutionLogRepository --> Database : uses
    WorkerRepository --> Database : uses
```
