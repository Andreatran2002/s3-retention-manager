# CLI Reference

Full command reference for `s3-retention`.

## Global Options

| Option | Description |
|--------|-------------|
| `--help` | Show help message |
| `--version` | Show version |

---

## `profile` — AWS Profile Management

### `profile list`

List all available AWS profiles from `~/.aws/credentials`.

```bash
s3-retention profile list
```

**Output:**
```
┌──────────────┬────────────┐
│ Profile Name │ Region     │
├──────────────┼────────────┤
│ default      │ us-east-1  │
│ production   │ ap-south-1 │
│ staging      │ us-west-2  │
└──────────────┴────────────┘
```

### `profile show <name>`

Show details of a specific AWS profile.

```bash
s3-retention profile show production
```

---

## `rule` — Retention Rule Management

### `rule add`

Add a new retention rule for an S3 prefix.

```bash
s3-retention rule add \
  --profile <profile_name> \
  --bucket <bucket_name> \
  --prefix <prefix> \
  --retention-days <days>
```

| Option | Required | Description |
|--------|----------|-------------|
| `--profile` | Yes | AWS profile name |
| `--bucket` | Yes | S3 bucket name |
| `--prefix` | Yes | S3 key prefix (e.g. `logs/nginx/`) |
| `--retention-days` | Yes | Number of days to retain objects |

### `rule list`

List all retention rules.

```bash
s3-retention rule list
```

### `rule show <id>`

Show details of a specific rule.

```bash
s3-retention rule show 1
```

### `rule update <id>`

Update a retention rule.

```bash
s3-retention rule update 1 --retention-days 60
```

| Option | Description |
|--------|-------------|
| `--retention-days` | New retention period in days |
| `--status` | New status: `active`, `paused` |

### `rule pause <id>`

Pause a retention rule (won't be processed during runs).

```bash
s3-retention rule pause 2
```

### `rule resume <id>`

Resume a paused retention rule.

```bash
s3-retention rule resume 2
```

### `rule delete <id>`

Soft-delete a retention rule (sets status to `deleted`).

```bash
s3-retention rule delete 3
```

---

## `run` — Execute Retention Enforcement

Run retention enforcement across all active rules.

```bash
s3-retention run [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--worker-count` | From config or 2 | Number of parallel workers |
| `--dry-run` | False | Preview deletions without actually deleting |

**Examples:**

```bash
# Run with 3 workers
s3-retention run --worker-count 3

# Preview mode
s3-retention run --dry-run
```

---

## `worker` — Worker Management

### `worker status`

Show currently active workers.

```bash
s3-retention worker status
```

### `worker cleanup`

Remove stale workers (processes that no longer exist).

```bash
s3-retention worker cleanup
```

---

## `config` — Configuration

### `config show`

Show current configuration.

```bash
s3-retention config show
```

### `config set <key> <value>`

Set a configuration value.

```bash
s3-retention config set worker_count 4
```

| Key | Default | Description |
|-----|---------|-------------|
| `worker_count` | 2 | Default number of parallel workers |
| `stale_worker_timeout` | 3600 | Seconds before a worker is considered stale |

---

## `log` — Execution Logs

### `log list`

Show recent execution logs.

```bash
s3-retention log list
```

| Option | Default | Description |
|--------|---------|-------------|
| `--limit` | 20 | Number of logs to show |

### `log show <id>`

Show details of a specific execution log.

```bash
s3-retention log show 42
```
