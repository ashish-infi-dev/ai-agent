#!/usr/bin/env python3
"""CLI entry point for the Agentic Database Tuner."""

import click
from rich.console import Console

from tuner.agent import run_agent
from tuner.config import settings
from tuner.inspect import get_schema_for_tables, run_explain_analyze
from tuner.monitor import get_slow_queries, warm_slow_queries

console = Console()


@click.group()
def cli() -> None:
    """Agentic Database Tuner & SQL Performance Optimizer."""


@cli.command()
@click.option("--limit", default=3, help="Max slow queries to process.")
@click.option("--skip-warm", is_flag=True, help="Skip warming demo queries.")
def run(limit: int, skip_warm: bool) -> None:
    """Run the full agent pipeline: Monitor -> Inspect -> Reason -> Experiment -> Deliver."""
    run_agent(limit=limit, skip_warm=skip_warm)


@cli.command()
@click.option("--limit", default=10, help="Number of slow queries to show.")
def monitor(limit: int) -> None:
    """Step 1 only: detect slow queries from pg_stat_statements."""
    warm_slow_queries()
    queries = get_slow_queries(limit=limit)
    if not queries:
        console.print("[yellow]No slow queries found.[/yellow]")
        return
    for q in queries:
        console.print(f"\n[bold]{q.query_id[:12]}[/bold] — {q.mean_time_ms:.1f}ms avg ({q.calls} calls)")
        console.print(q.query_text[:200])


@cli.command()
@click.argument("sql")
def explain(sql: str) -> None:
    """Step 2 only: run EXPLAIN ANALYZE on a query."""
    result = run_explain_analyze(sql)
    console.print(f"\n[bold]Execution time:[/bold] {result.execution_time_ms:.1f} ms")
    console.print(f"[bold]Seq Scan:[/bold] {result.uses_seq_scan}")
    console.print(f"\n{result.plan_text}")


@cli.command()
def schema() -> None:
    """Show schema for demo tables."""
    tables = get_schema_for_tables(["users", "orders", "order_items"])
    for t in tables:
        console.print(f"\n[bold]{t.table_name}[/bold] (~{t.row_estimate:,} rows)")
        console.print(f"  Columns: {', '.join(t.columns)}")
        for idx in t.indexes:
            console.print(f"  Index: {idx.index_name}")


@cli.command()
def status() -> None:
    """Show current configuration."""
    console.print("[bold]Configuration[/bold]")
    console.print(f"  Main DB:     {settings.database_url.split('@')[-1]}")
    console.print(f"  Sandbox DB:  {settings.sandbox_database_url.split('@')[-1]}")
    console.print(f"  Threshold:   {settings.slow_query_threshold_ms} ms")
    console.print(f"  LLM enabled: {settings.llm_enabled}")
    console.print(f"  Output dir:  {settings.output_dir}")


if __name__ == "__main__":
    cli()
