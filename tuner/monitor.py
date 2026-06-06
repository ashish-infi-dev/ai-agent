from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from tuner.config import settings
from tuner.db import execute, fetch_all, get_connection


@dataclass
class SlowQuery:
    query_id: str
    query_text: str
    calls: int
    mean_time_ms: float
    total_time_ms: float
    rows: int

    @property
    def is_slow(self) -> bool:
        return self.mean_time_ms >= settings.slow_query_threshold_ms


def normalize_query(query: str) -> str:
    """Collapse whitespace and replace literals for fingerprinting."""
    q = re.sub(r"\s+", " ", query.strip())
    q = re.sub(r"'[^']*'", "'?'", q)
    q = re.sub(r"\b\d+\b", "?", q)
    return q


def fingerprint_query(query: str) -> str:
    normalized = normalize_query(query)
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def ensure_pg_stat_statements() -> None:
    with get_connection() as conn:
        execute(conn, "CREATE EXTENSION IF NOT EXISTS pg_stat_statements")


def is_tunable_query(query: str) -> bool:
    """Only analyze read-only SELECT queries that can be safely re-run."""
    q = query.strip().upper()
    if not q.startswith("SELECT"):
        return False
    blocked = (
        "INSERT",
        "UPDATE",
        "DELETE",
        "GENERATE_SERIES",
        "PG_STAT_STATEMENTS",
        "CREATE EXTENSION",
        "COPY ",
    )
    return not any(token in q for token in blocked)


def get_slow_queries(limit: int = 10) -> list[SlowQuery]:
    ensure_pg_stat_statements()

    sql = """
        SELECT
            queryid::text AS query_id,
            query AS query_text,
            calls,
            mean_exec_time AS mean_time_ms,
            total_exec_time AS total_time_ms,
            rows
        FROM pg_stat_statements
        WHERE calls > 0
          AND mean_exec_time >= %s
          AND query ILIKE 'SELECT%%'
          AND query NOT ILIKE '%%pg_stat_statements%%'
          AND query NOT ILIKE '%%generate_series%%'
          AND query NOT ILIKE '%%EXPLAIN%%'
        ORDER BY total_exec_time DESC
        LIMIT %s
    """

    fetch_limit = max(limit * 5, 20)

    with get_connection() as conn:
        rows = fetch_all(conn, sql, (settings.slow_query_threshold_ms, fetch_limit))

    results: list[SlowQuery] = []
    for row in rows:
        sq = SlowQuery(
            query_id=row.get("query_id") or fingerprint_query(row["query_text"]),
            query_text=row["query_text"].strip(),
            calls=int(row["calls"]),
            mean_time_ms=float(row["mean_time_ms"]),
            total_time_ms=float(row["total_time_ms"]),
            rows=int(row["rows"] or 0),
        )
        if sq.is_slow and is_tunable_query(sq.query_text):
            results.append(sq)
        if len(results) >= limit:
            break
    return results


def warm_slow_queries() -> list[dict[str, Any]]:
    """Run demo slow queries to populate pg_stat_statements."""
    demo_queries = [
        "SELECT COUNT(*) FROM orders WHERE user_id = 12345",
        "SELECT id, total_cents FROM orders WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50",
        """
        SELECT o.id, o.total_cents, COUNT(oi.id)
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.id
        WHERE o.user_id = 9999
        GROUP BY o.id, o.total_cents
        """,
    ]
    timings: list[dict[str, Any]] = []
    with get_connection() as conn:
        for q in demo_queries:
            sql = q.strip()
            with conn.cursor() as cur:
                for _ in range(3):
                    cur.execute(sql)
                cur.execute(f"EXPLAIN (ANALYZE, BUFFERS) {sql}")
                plan_rows = cur.fetchall()
                plan_text = "\n".join(
                    r.get("QUERY PLAN") or next(iter(r.values())) for r in plan_rows
                )
                ms = _extract_execution_time(plan_text)
                timings.append({"query": sql, "execution_time_ms": ms})
            conn.commit()
    return timings


def _extract_execution_time(plan_text: str) -> float:
    match = re.search(r"Execution Time:\s*([\d.]+)\s*ms", plan_text)
    return float(match.group(1)) if match else 0.0
