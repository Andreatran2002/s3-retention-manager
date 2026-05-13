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
@click.argument("rule_id", type=int)
@click.pass_context
def rule_delete(ctx, rule_id):
    """Soft-delete a retention rule."""
    db = _get_db(ctx)
    try:
        repo = RuleRepository(db)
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
@click.pass_context
def run_cmd(ctx, worker_count, dry_run):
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
        )

        if dry_run:
            console.print("[yellow]🔍 DRY RUN MODE — no objects will be deleted[/yellow]\n")

        result = manager.run(dry_run=dry_run)

        if result.skipped:
            console.print(f"[yellow]⏭️  Skipped:[/yellow] {result.reason}")
        else:
            console.print(
                f"\n[green]✅ Completed:[/green] {result.rules_processed} rules processed, "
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
