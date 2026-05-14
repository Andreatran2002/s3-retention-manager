"""CLI entry point for S3 Retention Manager."""

import os
import sys

import click
from rich.console import Console
from rich.table import Table

from s3_retention import __version__
from s3_retention.config import Config
from s3_retention.database import Database
from s3_retention.repositories.execution_log_repository import ExecutionLogRepository
from s3_retention.repositories.rule_repository import RuleRepository
from s3_retention.repositories.worker_repository import WorkerRepository
from s3_retention.services.profile_loader import ProfileLoader
from s3_retention.services.worker_pool_manager import WorkerPoolManager
from s3_retention.utils.logging import setup_logging

console = Console()

_DEFAULT_DB_PATH = "./data/retention.db"
_DEFAULT_CREDENTIALS_PATH = os.path.expanduser("~/.aws/credentials")


@click.group()
@click.version_option(version=__version__)
@click.option(
    "--db-path",
    default=_DEFAULT_DB_PATH,
    envvar="S3R_DB_PATH",
    help="Path to SQLite database file.",
)
@click.option(
    "--credentials-path",
    default=_DEFAULT_CREDENTIALS_PATH,
    envvar="S3R_CREDENTIALS_PATH",
    help="Path to AWS credentials file.",
)
@click.option("--verbose", "-v", is_flag=True, help="Enable debug logging.")
@click.pass_context
def cli(ctx, db_path, credentials_path, verbose):
    """S3 Retention Manager — manage S3 object lifecycle with prefix-based retention rules."""
    setup_logging(verbose=verbose)
    ctx.ensure_object(dict)
    ctx.obj["db_path"] = db_path
    ctx.obj["credentials_path"] = credentials_path


def _get_db(ctx) -> Database:
    """Get an initialized database connection from context."""
    db = Database(ctx.obj["db_path"])
    db.connect()
    db.init_schema()
    return db


def _get_profile_loader(ctx) -> ProfileLoader:
    """Get a ProfileLoader from context."""
    return ProfileLoader(credentials_path=ctx.obj["credentials_path"])


def _parse_s3_uri(uri: str) -> tuple:
    """Parse an S3 URI into (bucket, prefix).

    Supports formats:
        s3://bucket/prefix/
        s3://bucket/
        s3://bucket
        bucket/prefix/
        bucket
    """
    uri = uri.strip()
    if uri.startswith("s3://"):
        uri = uri[5:]

    parts = uri.split("/", 1)
    bucket = parts[0]
    prefix = parts[1] if len(parts) > 1 else ""
    return bucket, prefix


# ──────────────────────────────────────────────
#  Profile commands
# ──────────────────────────────────────────────

@cli.group()
def profile():
    """Manage AWS profiles."""
    pass


@profile.command("list")
@click.pass_context
def profile_list(ctx):
    """List all available AWS profiles."""
    loader = _get_profile_loader(ctx)
    profiles = loader.list_profiles()

    table = Table(title="AWS Profiles")
    table.add_column("Profile Name", style="cyan bold")
    table.add_column("Region", style="green")
    table.add_column("Endpoint URL", style="yellow")

    for name in profiles:
        try:
            p = loader.load_profile(name)
            table.add_row(name, p.region, p.endpoint_url or "[dim]—[/dim]")
        except Exception:
            table.add_row(name, "[dim]unknown[/dim]", "[dim]—[/dim]")

    console.print(table)


@profile.command("show")
@click.argument("name")
@click.pass_context
def profile_show(ctx, name):
    """Show details of a specific AWS profile."""
    loader = _get_profile_loader(ctx)
    p = loader.load_profile(name)

    table = Table(title=f"Profile: {p.name}")
    table.add_column("Field", style="cyan")
    table.add_column("Value", style="white")

    table.add_row("Name", p.name)
    table.add_row("Access Key", f"{p.access_key[:8]}...{p.access_key[-4:]}")
    table.add_row("Region", p.region)
    if p.endpoint_url:
        table.add_row("Endpoint URL", p.endpoint_url)

    console.print(table)


# ──────────────────────────────────────────────
#  Rule commands
# ──────────────────────────────────────────────

@cli.group()
def rule():
    """Manage retention rules."""
    pass


@rule.command("add")
@click.option("--profile", "profile_name", required=True, help="AWS profile name.")
@click.option("--bucket", required=True, help="S3 bucket name.")
@click.option("--prefix", required=True, help="S3 key prefix (e.g. logs/nginx/).")
@click.option("--retention-days", required=True, type=int, help="Retention period in days.")
@click.pass_context
def rule_add(ctx, profile_name, bucket, prefix, retention_days):
    """Add a new retention rule."""
    from s3_retention.models.retention_rule import RetentionRule

    # Validate profile exists
    loader = _get_profile_loader(ctx)
    loader.load_profile(profile_name)

    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        new_rule = RetentionRule(
            profile_name=profile_name,
            bucket=bucket,
            prefix=prefix,
            retention_days=retention_days,
        )
        rule_id = repo.add(new_rule)
        console.print(f"[green]✅ Rule created[/green] (id={rule_id}): "
                       f"[cyan]{bucket}/{prefix}[/cyan] → {retention_days} days")
    finally:
        db.close()


@rule.command("generate")
@click.argument("path")
@click.option("--profile", "profile_name", required=True, help="AWS profile name.")
@click.option("--retention-days", required=True, type=int, help="Retention period in days.")
@click.option("--output", "-o", default=None, help="Write script to file instead of stdout.")
@click.pass_context
def rule_generate(ctx, path, profile_name, retention_days, output):
    """Generate a bash script to add retention rules for all sub-prefixes.

    Scans the given S3 path for sub-directories and outputs a script
    with one `s3-retention rule add` command per prefix.

    \b
    Examples:
        s3-retention rule generate s3://fidt-misc/backups/ --profile cloudflare --retention-days 90
        s3-retention rule generate s3://fidt-misc/backups/ --profile cloudflare --retention-days 90 -o rules.sh
    """
    loader = _get_profile_loader(ctx)
    profile = loader.load_profile(profile_name)
    s3_client = profile.get_s3_client()

    bucket, prefix = _parse_s3_uri(path)

    try:
        response = s3_client.list_objects_v2(
            Bucket=bucket,
            Prefix=prefix,
            Delimiter="/",
        )

        sub_prefixes = [cp["Prefix"] for cp in response.get("CommonPrefixes", [])]

        if not sub_prefixes:
            console.print("[dim]No sub-prefixes found.[/dim]")
            return

        lines = ["#!/usr/bin/env bash", f"# Auto-generated retention rules for s3://{bucket}/{prefix}", f"# Profile: {profile_name} | Retention: {retention_days} days", f"# Generated: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", f"# Sub-prefixes found: {len(sub_prefixes)}", "", "set -euo pipefail", ""]

        for sp in sub_prefixes:
            lines.append(
                f's3-retention rule add \\\n'
                f'  --profile {profile_name} \\\n'
                f'  --bucket {bucket} \\\n'
                f'  --prefix "{sp}" \\\n'
                f'  --retention-days {retention_days}\n'
            )

        script = "\n".join(lines)

        if output:
            with open(output, "w") as f:
                f.write(script)
            os.chmod(output, 0o755)
            console.print(f"[green]✅ Script written to {output}[/green] ({len(sub_prefixes)} rules)")
        else:
            console.print(script)

    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)


@rule.command("list")
@click.pass_context
def rule_list(ctx):
    """List all retention rules."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        rules = repo.list_all()

        if not rules:
            console.print("[dim]No retention rules configured.[/dim]")
            return

        table = Table(title="Retention Rules")
        table.add_column("ID", style="dim")
        table.add_column("Profile", style="cyan")
        table.add_column("Bucket", style="green")
        table.add_column("Prefix", style="green")
        table.add_column("Days", justify="right", style="yellow")
        table.add_column("Status", style="magenta")

        for r in rules:
            status_style = {
                "active": "[green]active[/green]",
                "paused": "[yellow]paused[/yellow]",
                "deleted": "[red]deleted[/red]",
            }.get(r.status, r.status)
            table.add_row(
                str(r.id), r.profile_name, r.bucket, r.prefix,
                str(r.retention_days), status_style,
            )

        console.print(table)
    finally:
        db.close()


@rule.command("show")
@click.argument("rule_id", type=int)
@click.pass_context
def rule_show(ctx, rule_id):
    """Show details of a specific rule."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        r = repo.get(rule_id)
        if r is None:
            console.print(f"[red]Rule {rule_id} not found.[/red]")
            sys.exit(1)

        table = Table(title=f"Rule #{r.id}")
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("ID", str(r.id))
        table.add_row("Profile", r.profile_name)
        table.add_row("Bucket", r.bucket)
        table.add_row("Prefix", r.prefix)
        table.add_row("Retention Days", str(r.retention_days))
        table.add_row("Status", r.status)
        table.add_row("Created At", str(r.created_at))
        table.add_row("Updated At", str(r.updated_at))

        console.print(table)
    finally:
        db.close()


@rule.command("update")
@click.argument("rule_id", type=int)
@click.option("--retention-days", type=int, help="New retention period in days.")
@click.option("--status", type=click.Choice(["active", "paused"]), help="New status.")
@click.pass_context
def rule_update(ctx, rule_id, retention_days, status):
    """Update a retention rule."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        r = repo.get(rule_id)
        if r is None:
            console.print(f"[red]Rule {rule_id} not found.[/red]")
            sys.exit(1)

        if retention_days is not None:
            r.retention_days = retention_days
        if status is not None:
            r.status = status

        repo.update(r)
        console.print(f"[green]✅ Rule {rule_id} updated.[/green]")
    finally:
        db.close()


@rule.command("delete")
@click.argument("rule_id", type=int, required=False)
@click.option("--all", "delete_all", is_flag=True, help="Delete all rules.")
@click.pass_context
def rule_delete(ctx, rule_id, delete_all):
    """Hard-delete a retention rule or all rules from the database completely."""
    if not rule_id and not delete_all:
        console.print("[red]Error:[/red] Must provide a rule ID or use --all.")
        sys.exit(1)

    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        if delete_all:
            rules = repo.list_all()
            deleted_count = 0
            for r in rules:
                repo.delete(r.id)
                deleted_count += 1
            console.print(f"[green]✅ Hard-deleted {deleted_count} rules from the database.[/green]")
        else:
            repo.delete(rule_id)
            console.print(f"[green]✅ Rule {rule_id} deleted.[/green]")
    finally:
        db.close()


@rule.command("pause")
@click.argument("rule_id", type=int)
@click.pass_context
def rule_pause(ctx, rule_id):
    """Pause a retention rule."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        r = repo.get(rule_id)
        if r is None:
            console.print(f"[red]Rule {rule_id} not found.[/red]")
            sys.exit(1)
        r.status = "paused"
        repo.update(r)
        console.print(f"[yellow]⏸  Rule {rule_id} paused.[/yellow]")
    finally:
        db.close()


@rule.command("resume")
@click.argument("rule_id", type=int)
@click.pass_context
def rule_resume(ctx, rule_id):
    """Resume a paused retention rule."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
        r = repo.get(rule_id)
        if r is None:
            console.print(f"[red]Rule {rule_id} not found.[/red]")
            sys.exit(1)
        r.status = "active"
        repo.update(r)
        console.print(f"[green]▶  Rule {rule_id} resumed.[/green]")
    finally:
        db.close()


# ──────────────────────────────────────────────
#  Run command
# ──────────────────────────────────────────────

@cli.command("run")
@click.option("--worker-count", type=int, default=None, help="Number of parallel workers.")
@click.option("--dry-run", is_flag=True, help="Preview deletions without actually deleting.")
@click.option("--max-scan-limit", type=int, default=100000, help="Max objects to scan per rule before stopping (prevents infinite loops/OOM).")
@click.option("--rule-id", type=int, default=None, help="Trigger a specific rule by ID (bypasses 24h skip logic).")
@click.pass_context
def run_cmd(ctx, worker_count, dry_run, max_scan_limit, rule_id):
    """Run retention enforcement across all active rules."""
    db = _get_db(ctx)
    try:
        config = Config.load_from_db(db)
        if worker_count is None:
            worker_count = config.worker_count

        rule_repo = RuleRepository(db)
        worker_repo = WorkerRepository(db)
        log_repo = ExecutionLogRepository(db)
        profile_loader = _get_profile_loader(ctx)

        manager = WorkerPoolManager(
            worker_count=worker_count,
            rule_repo=rule_repo,
            worker_repo=worker_repo,
            log_repo=log_repo,
            profile_loader=profile_loader,
            db_path=ctx.obj["db_path"],
        )

        if dry_run:
            console.print("[yellow]🔍 DRY RUN MODE — no objects will be deleted[/yellow]\n")

        # ── Rich progress tracking ──
        from threading import Lock
        from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeElapsedColumn

        rule_tasks = {}  # rule_id -> task_id
        rule_stats = {}  # rule_id -> dict of stats
        lock = Lock()

        progress = Progress(
            SpinnerColumn(),
            TextColumn("[bold]{task.description}"),
            BarColumn(bar_width=30),
            TextColumn("{task.fields[status]}"),
            TimeElapsedColumn(),
            console=console,
            expand=False,
        )

        def on_progress(event, data):
            rule = data.get("rule")
            if not rule:
                return

            with lock:
                if rule.id not in rule_tasks:
                    task_id = progress.add_task(
                        f"[cyan]{rule.bucket}/{rule.prefix}[/cyan]",
                        total=None,
                        status="[dim]starting…[/dim]",
                    )
                    rule_tasks[rule.id] = task_id
                    rule_stats[rule.id] = {"scanned": 0, "deleted": 0, "chunk_deleted": 0}

                task_id = rule_tasks[rule.id]
                stats = rule_stats[rule.id]

            if event == "scan_start":
                # Only update status if we haven't scanned much, to avoid flickering
                if stats["scanned"] == 0:
                    progress.update(task_id, status="[yellow]🔍 scanning…[/yellow]")
            elif event == "scan_page":
                chunk_scanned = data.get("scanned", 0)
                total_scanned = stats["scanned"] + chunk_scanned
                # For UI stability, we don't show chunk_expired because we accumulate deleted instead.
                progress.update(
                    task_id,
                    status=f"[yellow]🔍 scanned {total_scanned:,}[/yellow]",
                )
            elif event == "scan_done":
                expired = data.get("expired_count", 0)
                if expired > 0:
                    progress.update(task_id, status=f"[red]🗑  deleting chunk...[/red]")
            elif event == "delete_batch":
                chunk_deleted = data.get("deleted", 0)
                total_deleted = stats["deleted"] + chunk_deleted
                progress.update(
                    task_id, status=f"[red]🗑  deleted {total_deleted:,}[/red]"
                )
            elif event == "chunk_done":
                stats["scanned"] += data.get("scanned", 0)
                stats["deleted"] += data.get("deleted", 0)
                # Keep it spinning while we transition to the next chunk
                progress.update(task_id, status=f"[yellow]⏳ next chunk...[/yellow]")
            elif event == "done":
                # Emitted by WorkerPoolManager when no more chunks
                progress.update(
                    task_id, total=1, completed=1,
                    status=f"[green]✅ done — scanned {stats['scanned']:,}, deleted {stats['deleted']:,}[/green]",
                )
            elif event == "error":
                err = data.get("error", "unknown")
                progress.update(task_id, total=1, completed=1,
                                status=f"[red]❌ {err[:60]}[/red]")

        with progress:
            result = manager.run(
                dry_run=dry_run,
                on_progress=on_progress,
                max_scan_limit=max_scan_limit,
                rule_id=rule_id,
            )

        console.print()
        if result.skipped:
            console.print(f"[yellow]⏭️  Skipped:[/yellow] {result.reason}")
        else:
            console.print(
                f"[green]✅ Completed:[/green] {result.rules_processed} rules processed, "
                f"{result.total_deleted} objects deleted"
            )
            if result.errors:
                console.print(f"\n[red]⚠️  Errors ({len(result.errors)}):[/red]")
                for err in result.errors:
                    console.print(f"  • {err}")
    finally:
        db.close()


# ──────────────────────────────────────────────
#  Worker commands
# ──────────────────────────────────────────────

@cli.group()
def worker():
    """Manage workers."""
    pass


@worker.command("status")
@click.pass_context
def worker_status(ctx):
    """Show currently active workers."""
    db = _get_db(ctx)
    try:
        repo = WorkerRepository(db)
        workers = repo.list_active()

        if not workers:
            console.print("[dim]No active workers.[/dim]")
            return

        table = Table(title="Active Workers")
        table.add_column("Worker ID", style="cyan")
        table.add_column("PID", style="yellow")
        table.add_column("Started At", style="green")

        for w in workers:
            table.add_row(w.worker_id, str(w.pid), str(w.started_at))

        console.print(table)
    finally:
        db.close()


@worker.command("cleanup")
@click.pass_context
def worker_cleanup(ctx):
    """Remove stale workers (crashed processes)."""
    db = _get_db(ctx)
    try:
        repo = WorkerRepository(db)
        removed = repo.cleanup_stale()
        console.print(f"[green]✅ Cleaned up {removed} stale worker(s).[/green]")
    finally:
        db.close()


# ──────────────────────────────────────────────
#  Config commands
# ──────────────────────────────────────────────

@cli.group()
def config():
    """Manage configuration."""
    pass


@config.command("show")
@click.pass_context
def config_show(ctx):
    """Show current configuration."""
    db = _get_db(ctx)
    try:
        cfg = Config.load_from_db(db)
        all_config = cfg.get_all(db)

        table = Table(title="Configuration")
        table.add_column("Key", style="cyan")
        table.add_column("Value", style="white")

        for key, value in sorted(all_config.items()):
            table.add_row(key, str(value))

        console.print(table)
    finally:
        db.close()


@config.command("set")
@click.argument("key")
@click.argument("value")
@click.pass_context
def config_set(ctx, key, value):
    """Set a configuration value."""
    db = _get_db(ctx)
    try:
        cfg = Config.load_from_db(db)
        cfg.set_value(db, key, value)
        console.print(f"[green]✅ Config updated:[/green] {key} = {value}")
    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)
    finally:
        db.close()


# ──────────────────────────────────────────────
#  Log commands
# ──────────────────────────────────────────────

@cli.group()
def log():
    """View execution logs."""
    pass


@log.command("list")
@click.option("--limit", default=20, help="Number of logs to show.")
@click.pass_context
def log_list(ctx, limit):
    """Show recent execution logs."""
    db = _get_db(ctx)
    try:
        repo = ExecutionLogRepository(db)
        logs = repo.get_recent(limit=limit)

        if not logs:
            console.print("[dim]No execution logs.[/dim]")
            return

        table = Table(title="Recent Execution Logs")
        table.add_column("ID", style="dim")
        table.add_column("Rule ID", style="cyan")
        table.add_column("Worker", style="dim")
        table.add_column("Scanned", justify="right")
        table.add_column("Deleted", justify="right", style="red")
        table.add_column("Status", style="magenta")
        table.add_column("Started", style="green")

        for l in logs:
            status_style = {
                "completed": "[green]completed[/green]",
                "failed": "[red]failed[/red]",
                "running": "[yellow]running[/yellow]",
            }.get(l.status, l.status)
            table.add_row(
                str(l.id), str(l.rule_id),
                l.worker_id[:12] + "...",
                str(l.objects_scanned), str(l.objects_deleted),
                status_style, str(l.started_at),
            )

        console.print(table)
    finally:
        db.close()


@log.command("show")
@click.argument("log_id", type=int)
@click.pass_context
def log_show(ctx, log_id):
    """Show details of a specific execution log."""
    db = _get_db(ctx)
    try:
        repo = ExecutionLogRepository(db)
        l = repo.get(log_id)
        if l is None:
            console.print(f"[red]Log {log_id} not found.[/red]")
            sys.exit(1)

        table = Table(title=f"Execution Log #{l.id}")
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("ID", str(l.id))
        table.add_row("Rule ID", str(l.rule_id))
        table.add_row("Worker ID", l.worker_id)
        table.add_row("Started At", str(l.started_at))
        table.add_row("Finished At", str(l.finished_at))
        table.add_row("Objects Scanned", str(l.objects_scanned))
        table.add_row("Objects Deleted", str(l.objects_deleted))
        table.add_row("Status", l.status)
        if l.error_message:
            table.add_row("Error", l.error_message)

        console.print(table)
    finally:
        db.close()

# ──────────────────────────────────────────────
#  S3 commands (browse/inspect)
# ──────────────────────────────────────────────

@cli.group()
def s3():
    """Browse and inspect S3 buckets."""
    pass




@s3.command("buckets")
@click.option("--profile", "profile_name", required=True, help="AWS profile name.")
@click.pass_context
def s3_buckets(ctx, profile_name):
    """List all S3 buckets for a profile."""
    loader = _get_profile_loader(ctx)
    profile = loader.load_profile(profile_name)
    s3_client = profile.get_s3_client()

    try:
        response = s3_client.list_buckets()
        buckets = response.get("Buckets", [])

        if not buckets:
            console.print("[dim]No buckets found.[/dim]")
            return

        table = Table(title=f"S3 Buckets ({profile_name})")
        table.add_column("#", style="dim", justify="right")
        table.add_column("Bucket Name", style="cyan bold")
        table.add_column("Created", style="green")

        for i, b in enumerate(buckets, 1):
            created = b.get("CreationDate", "")
            if hasattr(created, "strftime"):
                created = created.strftime("%Y-%m-%d %H:%M:%S")
            table.add_row(str(i), b["Name"], str(created))

        console.print(table)
        console.print(f"\n  [dim]{len(buckets)} bucket(s)[/dim]")

    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)


@s3.command("ls")
@click.argument("path")
@click.option("--profile", "profile_name", required=True, help="AWS profile name.")
@click.option("--max-keys", default=100, help="Maximum number of items to show.")
@click.pass_context
def s3_ls(ctx, path, profile_name, max_keys):
    """List objects and prefixes at an S3 path.

    PATH can be in s3://bucket/prefix/ or bucket/prefix/ format.

    \b
    Examples:
        s3-retention s3 ls s3://my-bucket/ --profile prod
        s3-retention s3 ls s3://my-bucket/logs/nginx/ --profile prod
        s3-retention s3 ls my-bucket/data/ --profile prod
    """
    loader = _get_profile_loader(ctx)
    profile = loader.load_profile(profile_name)
    s3_client = profile.get_s3_client()

    bucket, prefix = _parse_s3_uri(path)

    try:
        # Use delimiter to get "directory" listing
        response = s3_client.list_objects_v2(
            Bucket=bucket,
            Prefix=prefix,
            Delimiter="/",
            MaxKeys=max_keys,
        )

        # Show current path
        console.print(f"\n  [cyan bold]s3://{bucket}/{prefix}[/cyan bold]\n")

        table = Table(show_header=True, box=None, pad_edge=False)
        table.add_column("Type", style="dim", width=6)
        table.add_column("Last Modified", style="green", width=20)
        table.add_column("Size", justify="right", style="yellow", width=12)
        table.add_column("Name", style="white")

        item_count = 0

        # Show "directories" (common prefixes)
        for cp in response.get("CommonPrefixes", []):
            dir_name = cp["Prefix"]
            if prefix:
                dir_name = dir_name[len(prefix):]
            table.add_row("[blue]DIR[/blue]", "—", "—", f"[blue]{dir_name}[/blue]")
            item_count += 1

        # Show files
        for obj in response.get("Contents", []):
            key = obj["Key"]
            if key == prefix:
                continue  # Skip the prefix itself
            display_name = key[len(prefix):] if prefix else key

            # Format size
            size = obj.get("Size", 0)
            if size >= 1024 * 1024 * 1024:
                size_str = f"{size / (1024**3):.1f} GB"
            elif size >= 1024 * 1024:
                size_str = f"{size / (1024**2):.1f} MB"
            elif size >= 1024:
                size_str = f"{size / 1024:.1f} KB"
            else:
                size_str = f"{size} B"

            last_modified = obj.get("LastModified", "")
            if hasattr(last_modified, "strftime"):
                last_modified = last_modified.strftime("%Y-%m-%d %H:%M:%S")

            table.add_row("FILE", str(last_modified), size_str, display_name)
            item_count += 1

        if item_count == 0:
            console.print("  [dim]Empty — no objects or prefixes found.[/dim]")
        else:
            console.print(table)
            console.print(f"\n  [dim]{item_count} item(s)[/dim]")

            if response.get("IsTruncated", False):
                console.print("  [dim](truncated — use --max-keys to show more)[/dim]")

    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)


if __name__ == "__main__":
    cli()
