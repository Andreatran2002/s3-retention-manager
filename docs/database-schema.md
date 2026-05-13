# Database Schema

## Overview

S3 Retention Manager uses SQLite (`./data/retention.db`) for persistent storage of retention rules, execution logs, active worker tracking, and application configuration.

## Tables

### `retention_rules`

Stores retention policies for S3 prefixes.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PRIMARY KEY AUTOINCREMENT | Unique rule ID |
| `profile_name` | TEXT | NOT NULL | AWS profile name from ~/.aws/credentials |
| `bucket` | TEXT | NOT NULL | S3 bucket name |
| `prefix` | TEXT | NOT NULL | S3 key prefix (directory-style, e.g. `logs/nginx/`) |
| `retention_days` | INTEGER | NOT NULL | Number of days to retain objects |
| `status` | TEXT | NOT NULL DEFAULT 'active' | Rule status: `active`, `paused`, `deleted` |
| `created_at` | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP | When the rule was created |
| `updated_at` | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP | When the rule was last updated |

**Constraints:** `UNIQUE(bucket, prefix)`

### `execution_logs`

Audit trail for each retention enforcement run.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PRIMARY KEY AUTOINCREMENT | Unique log ID |
| `rule_id` | INTEGER | NOT NULL, FK → retention_rules(id) | Which rule was enforced |
| `worker_id` | TEXT | NOT NULL | UUID of the worker that processed this rule |
| `started_at` | TIMESTAMP | NOT NULL | When enforcement started |
| `finished_at` | TIMESTAMP | | When enforcement finished |
| `objects_scanned` | INTEGER | DEFAULT 0 | Number of objects scanned |
| `objects_deleted` | INTEGER | DEFAULT 0 | Number of objects deleted |
| `status` | TEXT | NOT NULL DEFAULT 'running' | Status: `running`, `completed`, `failed` |
| `error_message` | TEXT | | Error details if status is `failed` |

### `active_workers`

Tracks currently running workers for concurrency control.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `worker_id` | TEXT | PRIMARY KEY | UUID of the worker |
| `pid` | INTEGER | NOT NULL | OS process ID |
| `started_at` | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP | When the worker started |

### `config`

Key-value store for application configuration.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `key` | TEXT | PRIMARY KEY | Configuration key |
| `value` | TEXT | NOT NULL | Configuration value |
| `updated_at` | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP | Last update time |

## ERD

```mermaid
erDiagram
    retention_rules {
        int id PK
        text profile_name
        text bucket
        text prefix
        int retention_days
        text status
        timestamp created_at
        timestamp updated_at
    }

    execution_logs {
        int id PK
        int rule_id FK
        text worker_id
        timestamp started_at
        timestamp finished_at
        int objects_scanned
        int objects_deleted
        text status
        text error_message
    }

    active_workers {
        text worker_id PK
        int pid
        timestamp started_at
    }

    config {
        text key PK
        text value
        timestamp updated_at
    }

    retention_rules ||--o{ execution_logs : "has many"
```

## SQL Schema

```sql
CREATE TABLE IF NOT EXISTS retention_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_name TEXT NOT NULL,
    bucket TEXT NOT NULL,
    prefix TEXT NOT NULL,
    retention_days INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(bucket, prefix)
);

CREATE TABLE IF NOT EXISTS execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL,
    worker_id TEXT NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    objects_scanned INTEGER DEFAULT 0,
    objects_deleted INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    error_message TEXT,
    FOREIGN KEY (rule_id) REFERENCES retention_rules(id)
);

CREATE TABLE IF NOT EXISTS active_workers (
    worker_id TEXT PRIMARY KEY,
    pid INTEGER NOT NULL,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```
