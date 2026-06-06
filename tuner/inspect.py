from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from tuner.db import fetch_all, get_connection


@dataclass
class IndexInfo:
    table_name: str
    index_name: str
    index_def: str


@dataclass
class TableInfo:
    table_name: str
    row_estimate: int
    columns: list[str] = field(default_factory=list)
    indexes: list[IndexInfo] = field(default_factory=list)


@dataclass
class ExplainResult:
    query: str
    plan_text: str
    plan_json: dict[str, Any]
    execution_time_ms: float
    uses_seq_scan: bool
    scanned_tables: list[str]
    warnings: list[str]


def get_schema_for_tables(table_names: list[str]) -> list[TableInfo]:
    if not table_names:
        return []

    tables_sql = """
        SELECT
            c.relname AS table_name,
            c.reltuples::bigint AS row_estimate
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relkind = 'r'
          AND c.relname = ANY(%s)
        ORDER BY c.relname
    """

    columns_sql = """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = ANY(%s)
        ORDER BY table_name, ordinal_position
    """

    indexes_sql = """
        SELECT tablename AS table_name, indexname AS index_name, indexdef AS index_def
        FROM pg_indexes
        WHERE schemaname = 'public'
          AND tablename = ANY(%s)
        ORDER BY tablename, indexname
    """

    with get_connection() as conn:
        table_rows = fetch_all(conn, tables_sql, (table_names,))
        col_rows = fetch_all(conn, columns_sql, (table_names,))
        idx_rows = fetch_all(conn, indexes_sql, (table_names,))

    columns_by_table: dict[str, list[str]] = {}
    for row in col_rows:
        columns_by_table.setdefault(row["table_name"], []).append(row["column_name"])

    indexes_by_table: dict[str, list[IndexInfo]] = {}
    for row in idx_rows:
        indexes_by_table.setdefault(row["table_name"], []).append(
            IndexInfo(
                table_name=row["table_name"],
                index_name=row["index_name"],
                index_def=row["index_def"],
            )
        )

    return [
        TableInfo(
            table_name=row["table_name"],
            row_estimate=int(row["row_estimate"] or 0),
            columns=columns_by_table.get(row["table_name"], []),
            indexes=indexes_by_table.get(row["table_name"], []),
        )
        for row in table_rows
    ]


def extract_tables_from_query(query: str) -> list[str]:
    patterns = [
        r"\bFROM\s+([a-zA-Z_][a-zA-Z0-9_]*)",
        r"\bJOIN\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    ]
    tables: list[str] = []
    for pattern in patterns:
        for match in re.finditer(pattern, query, re.IGNORECASE):
            table = match.group(1).lower()
            if table not in tables:
                tables.append(table)
    return tables


def run_explain_analyze(query: str, dsn: str | None = None) -> ExplainResult:
    explain_sql = f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {query}"

    with get_connection(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(explain_sql)
            raw = cur.fetchone()
            if raw is None:
                raise ValueError("EXPLAIN returned no rows")
            plan_value = raw.get("QUERY PLAN") or next(iter(raw.values()))
            plan_json = plan_value[0] if isinstance(plan_value, list) else plan_value

        with conn.cursor() as cur:
            cur.execute(f"EXPLAIN (ANALYZE, BUFFERS) {query}")
            plan_text = "\n".join(
                r.get("QUERY PLAN") or next(iter(r.values())) for r in cur.fetchall()
            )

    execution_time_ms = _extract_execution_time(plan_text)
    scanned_tables = extract_tables_from_query(query)
    uses_seq_scan = "Seq Scan" in plan_text
    warnings = _analyze_plan_issues(plan_json, plan_text)

    return ExplainResult(
        query=query.strip(),
        plan_text=plan_text,
        plan_json=plan_json,
        execution_time_ms=execution_time_ms,
        uses_seq_scan=uses_seq_scan,
        scanned_tables=scanned_tables,
        warnings=warnings,
    )


def _extract_execution_time(plan_text: str) -> float:
    match = re.search(r"Execution Time:\s*([\d.]+)\s*ms", plan_text)
    return float(match.group(1)) if match else 0.0


def _analyze_plan_issues(plan_json: dict[str, Any], plan_text: str) -> list[str]:
    warnings: list[str] = []
    if "Seq Scan" in plan_text:
        warnings.append("Sequential scan detected — likely missing index for filter/join columns.")
    if "Sort" in plan_text and "external" in plan_text.lower():
        warnings.append("External sort detected — query may need more work_mem or better index for ORDER BY.")
    if "Nested Loop" in plan_text and "rows=" in plan_text:
        warnings.append("Nested loop join — verify inner side has supporting indexes.")
    if "rows=1" in plan_text and "rows=1" in plan_text:
        pass  # placeholder for future cardinality checks

    plan_str = json.dumps(plan_json)
    if '"Actual Rows"' in plan_str and '"Plan Rows"' in plan_str:
        warnings.append("Check estimated vs actual row counts — stale statistics may cause bad plans.")

    return warnings
