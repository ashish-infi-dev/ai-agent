from __future__ import annotations

from dataclasses import dataclass, field

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from tuner.deliver import (
    generate_chart,
    write_migration,
    write_pr_body,
    write_report,
)
from tuner.experiment import ExperimentResult, run_experiment
from tuner.inspect import get_schema_for_tables, run_explain_analyze
from tuner.monitor import SlowQuery, get_slow_queries, warm_slow_queries
from tuner.reason import OptimizationProposal, propose_optimizations

console = Console()


@dataclass
class TuningResult:
    slow_query: SlowQuery
    proposals: list[OptimizationProposal] = field(default_factory=list)
    experiments: list[ExperimentResult] = field(default_factory=list)
    best_proposal: OptimizationProposal | None = None
    best_experiment: ExperimentResult | None = None
    migration_path: str | None = None
    report_path: str | None = None
    chart_path: str | None = None
    pr_body_path: str | None = None


def run_agent(limit: int = 3, skip_warm: bool = False) -> list[TuningResult]:
    console.print(Panel.fit(
        "[bold cyan]Agentic Database Tuner[/bold cyan]\n"
        "Monitor -> Inspect -> Reason -> Experiment -> Deliver",
        border_style="cyan",
    ))

    # Step 1: Monitor
    console.print("\n[bold]Step 1: Monitor[/bold] - detecting slow queries...")
    if not skip_warm:
        console.print("  Warming pg_stat_statements with demo queries...")
        warm_slow_queries()

    slow_queries = get_slow_queries(limit=limit)
    if not slow_queries:
        console.print("[yellow]No slow queries found above threshold. Try lowering SLOW_QUERY_THRESHOLD_MS.[/yellow]")
        return []

    table = Table(title="Slow Queries Detected")
    table.add_column("ID", style="dim")
    table.add_column("Mean (ms)", justify="right")
    table.add_column("Calls", justify="right")
    table.add_column("Query", max_width=60)
    for sq in slow_queries:
        table.add_row(
            sq.query_id[:12],
            f"{sq.mean_time_ms:.1f}",
            str(sq.calls),
            sq.query_text[:60] + ("..." if len(sq.query_text) > 60 else ""),
        )
    console.print(table)

    results: list[TuningResult] = []

    for sq in slow_queries:
        console.print(f"\n[bold]Processing query[/bold] {sq.query_id[:12]}...")

        # Step 2: Inspect
        console.print("  [bold]Step 2: Inspect[/bold] - running EXPLAIN ANALYZE...")
        explain = run_explain_analyze(sq.query_text)
        schema = get_schema_for_tables(explain.scanned_tables)

        console.print(f"    Execution: {explain.execution_time_ms:.1f}ms | Seq Scan: {explain.uses_seq_scan}")
        for warning in explain.warnings:
            console.print(f"    [yellow]! {warning}[/yellow]")

        # Step 3: Reason
        console.print("  [bold]Step 3: Reason[/bold] - generating optimization proposals...")
        proposals = propose_optimizations(sq.query_text, explain, schema)
        if not proposals:
            console.print("    [yellow]No proposals generated for this query.[/yellow]")
            results.append(TuningResult(slow_query=sq, proposals=[]))
            continue

        for i, p in enumerate(proposals[:3], 1):
            console.print(f"    {i}. {p.title} [{p.risk_level}]")

        # Step 4: Experiment
        console.print("  [bold]Step 4: Experiment[/bold] - testing in sandbox...")
        experiments: list[ExperimentResult] = []
        best_exp: ExperimentResult | None = None
        best_prop: OptimizationProposal | None = None

        for proposal in proposals[:3]:
            if proposal.proposal_type.value == "analyze_table":
                continue
            exp = run_experiment(sq.query_text, proposal)
            experiments.append(exp)
            status = "[green]OK[/green]" if exp.success else "[red]FAIL[/red]"
            console.print(
                f"    {status} {proposal.title}: "
                f"{exp.baseline_ms:.1f}ms -> {exp.optimized_ms:.1f}ms ({exp.speedup_factor}x)"
            )
            if exp.success and (best_exp is None or exp.speedup_factor > best_exp.speedup_factor):
                best_exp = exp
                best_prop = proposal

        result = TuningResult(
            slow_query=sq,
            proposals=proposals,
            experiments=experiments,
            best_proposal=best_prop,
            best_experiment=best_exp,
        )

        if not best_prop or not best_exp:
            console.print("    [yellow]No successful optimization found.[/yellow]")
            results.append(result)
            continue

        # Step 5: Deliver
        console.print("  [bold]Step 5: Deliver[/bold] - generating artifacts...")
        chart = generate_chart(best_exp, sq.query_id)
        migration = write_migration(best_prop, best_exp, sq.query_id)
        report = write_report(sq, explain, best_prop, best_exp, chart)
        pr_body = write_pr_body(sq, best_prop, best_exp, migration)

        result.migration_path = str(migration)
        result.report_path = str(report)
        result.chart_path = str(chart)
        result.pr_body_path = str(pr_body)

        console.print(f"    [green]Migration:[/green] {migration}")
        console.print(f"    [green]Report:[/green] {report}")
        console.print(f"    [green]Chart:[/green] {chart}")
        console.print(f"    [green]PR body:[/green] {pr_body}")

        results.append(result)

    _print_summary(results)
    return results


def _print_summary(results: list[TuningResult]) -> None:
    successful = [r for r in results if r.best_experiment and r.best_experiment.success]
    console.print(f"\n[bold]Summary:[/bold] {len(successful)}/{len(results)} queries optimized successfully.")
    if successful:
        console.print("\n[bold green]Output files are in ./output/[/bold green]")
        console.print("  migrations/  - SQL files ready for review")
        console.print("  reports/     - detailed analysis markdown")
        console.print("  charts/      - before/after performance charts")
        console.print("  prs/         - PR description templates")
