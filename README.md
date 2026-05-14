# S3 Retention Manager

Manage S3 object lifecycle with prefix-based retention rules and concurrent worker execution.

## Features

- **AWS Profile Integration** — Reads profiles from `~/.aws/credentials`
- **Prefix-based Retention Rules** — Set retention periods for S3 directory prefixes
- **Automatic Cleanup** — Deletes expired objects based on retention rules
- **Concurrent Workers** — Configurable worker pool for parallel processing
- **Concurrency Guard** — Prevents over-scheduling when workers are already running
- **Execution Logging** — Full audit trail stored in SQLite
- **Dry Run Mode** — Preview deletions without actually removing objects

## Installation

```bash
# Clone & install
git clone <repo-url>
cd s3-retention-manager

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install with dev dependencies
pip install -e ".[dev]"
```

## Quick Start

```bash
# 1. List available AWS profiles
s3-retention profile list

# 2. Add a retention rule (delete objects older than 30 days)
s3-retention rule add \
  --profile production \
  --bucket my-app-logs \
  --prefix logs/nginx/ \
  --retention-days 30

# 3. Preview what would be deleted (dry run)
s3-retention run --dry-run

# 4. Run retention enforcement with 3 parallel workers
s3-retention run --worker-count 3
```

## Usage Examples

### Managing Retention Rules

```bash
# Add rules for different prefixes
s3-retention rule add --profile prod --bucket data-lake --prefix raw/events/ --retention-days 90
s3-retention rule add --profile prod --bucket data-lake --prefix tmp/staging/ --retention-days 7

# List all rules
s3-retention rule list

# Update retention period
s3-retention rule update 1 --retention-days 60

# Pause a rule temporarily
s3-retention rule pause 2

# Resume a paused rule
s3-retention rule resume 2

# Delete a rule
s3-retention rule delete 3
```

### Bulk Rule Generation

```bash
# Generate a bash script with rules for all sub-prefixes
s3-retention rule generate s3://fidt-misc/backups/ \
  --profile cloudflare --retention-days 90

# Save to file, review, then run
s3-retention rule generate s3://my-bucket/logs/ \
  --profile prod --retention-days 30 -o add_rules.sh

cat add_rules.sh    # review
./add_rules.sh      # execute
```

### Running Cleanup

```bash
# Run with default worker count
s3-retention run

# Run with specific worker count
s3-retention run --worker-count 5

# Dry run to preview deletions
s3-retention run --dry-run --worker-count 3
```

### Monitoring

```bash
# Check active workers
s3-retention worker status

# Clean up stale workers (crashed processes)
s3-retention worker cleanup

# View recent execution logs
s3-retention log list

# View details of a specific execution
s3-retention log show 42
```

### Browsing S3

```bash
# List all buckets in a profile
s3-retention s3 buckets --profile prod

# List objects at an S3 path
s3-retention s3 ls s3://my-bucket/ --profile prod

# Browse a specific prefix
s3-retention s3 ls s3://my-bucket/logs/nginx/ --profile prod

# Show more items (default 100)
s3-retention s3 ls s3://my-bucket/ --profile prod --max-keys 500
```

### Configuration

```bash
# Set default worker count
s3-retention config set worker_count 4

# View current configuration
s3-retention config show
```

### Cron Setup

```bash
# Run every hour with 3 workers
# The concurrency guard will skip if workers are already running
0 * * * * cd /path/to/s3-retention-manager && ./venv/bin/s3-retention run --worker-count 3
```

## Documentation

Detailed documentation is available in the [docs/](docs/) directory:

- [Architecture](docs/architecture.md) — System diagram, sequence diagrams, UML
- [Database Schema](docs/database-schema.md) — SQLite tables & ERD
- [Concurrency](docs/concurrency.md) — Worker pool & guard logic
- [CLI Reference](docs/cli-reference.md) — Full command reference

## License

MIT
