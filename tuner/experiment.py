from __future__ import annotations

import re
import time
from dataclasses import dataclass

from tuner.config import settings
from tuner.db import execute, get_connection
from tuner.inspect import run_explain_analyze
from tuner.reason import OptimizationProposal, ProposalType


@dataclass
class BenchmarkResult:
    run_number: int
    execution_time_ms: float


@dataclass
class ExperimentResult:
    proposal_title: str
    baseline_ms: float
    optimized_ms: float
    speedup_factor: float
    improvement_pct: float
    baseline_runs: list[float]
    optimized_runs: list[float]
    success: bool
    notes: str


def sync_sandbox_schema() -> None:
    """Copy schema + data from main DB into sandbox for realistic experiments."""
    tables = ["users", "orders", "order_items"]

    with get_connection() as main_conn, get_connection(settings.sandbox_database_url) as sandbox_conn:
        for table in tables:
            execute(sandbox_conn, f"TRUNCATE {table} RESTART IDENTITY CASCADE")

        for table in tables:
            with main_conn.cursor() as src, sandbox_conn.cursor() as dst:
                with src.copy(f"COPY {table} TO STDOUT (FORMAT BINARY)") as copy_out:
                    data = copy_out.read()
                with dst.copy(f"COPY {table} FROM STDIN (FORMAT BINARY)") as copy_in:
                    copy_in.write(data)
            sandbox_conn.commit()

        for table in tables:
            execute(sandbox_conn, f"ANALYZE {table}")


def apply_proposal_to_sandbox(proposal: OptimizationProposal) -> None:
    sql = proposal.sql
    if proposal.proposal_type == ProposalType.CREATE_INDEX:
        sql = sql.replace("CREATE INDEX CONCURRENTLY", "CREATE INDEX")
        sql = sql.replace("DROP INDEX CONCURRENTLY", "DROP INDEX")

    with get_connection(settings.sandbox_database_url) as conn:
        execute(conn, sql)


def benchmark_query(query: str, iterations: int = 5, dsn: str | None = None) -> list[BenchmarkResult]:
    results: list[BenchmarkResult] = []
    for i in range(iterations):
        explain = run_explain_analyze(query, dsn=dsn)
        results.append(BenchmarkResult(run_number=i + 1, execution_time_ms=explain.execution_time_ms))
        time.sleep(0.05)
    return results


def run_experiment(
    query: str,
    proposal: OptimizationProposal,
    iterations: int = 5,
) -> ExperimentResult:
    sync_sandbox_schema()

    baseline = benchmark_query(query, iterations=iterations, dsn=settings.sandbox_database_url)
    baseline_times = [b.execution_time_ms for b in baseline]
    baseline_avg = sum(baseline_times) / len(baseline_times)

    notes = ""
    success = True

    try:
        apply_proposal_to_sandbox(proposal)
    except Exception as exc:
        return ExperimentResult(
            proposal_title=proposal.title,
            baseline_ms=baseline_avg,
            optimized_ms=baseline_avg,
            speedup_factor=1.0,
            improvement_pct=0.0,
            baseline_runs=baseline_times,
            optimized_runs=baseline_times,
            success=False,
            notes=f"Failed to apply proposal: {exc}",
        )

    optimized = benchmark_query(query, iterations=iterations, dsn=settings.sandbox_database_url)
    optimized_times = [o.execution_time_ms for o in optimized]
    optimized_avg = sum(optimized_times) / len(optimized_times)

    if optimized_avg >= baseline_avg:
        success = False
        notes = "No measurable improvement — proposal rejected for this query."

    speedup = baseline_avg / optimized_avg if optimized_avg > 0 else 1.0
    improvement = ((baseline_avg - optimized_avg) / baseline_avg * 100) if baseline_avg > 0 else 0.0

    return ExperimentResult(
        proposal_title=proposal.title,
        baseline_ms=baseline_avg,
        optimized_ms=optimized_avg,
        speedup_factor=round(speedup, 2),
        improvement_pct=round(improvement, 1),
        baseline_runs=baseline_times,
        optimized_runs=optimized_times,
        success=success,
        notes=notes or "Optimization improved query execution time in sandbox.",
    )


def rollback_proposal_in_sandbox(proposal: OptimizationProposal) -> None:
    rollback = proposal.rollback_sql
    if not rollback or rollback.strip().startswith("--"):
        return
    rollback = rollback.replace("DROP INDEX CONCURRENTLY", "DROP INDEX")
    with get_connection(settings.sandbox_database_url) as conn:
        execute(conn, rollback)
