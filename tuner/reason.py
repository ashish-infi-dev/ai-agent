from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from tuner.config import settings
from tuner.inspect import ExplainResult, TableInfo


class ProposalType(str, Enum):
    CREATE_INDEX = "create_index"
    REWRITE_QUERY = "rewrite_query"
    ANALYZE_TABLE = "analyze_table"


@dataclass
class OptimizationProposal:
    proposal_type: ProposalType
    title: str
    description: str
    sql: str
    rollback_sql: str
    risk_level: str
    expected_impact: str
    affected_tables: list[str]


def propose_optimizations(
    query: str,
    explain: ExplainResult,
    schema: list[TableInfo],
) -> list[OptimizationProposal]:
    proposals: list[OptimizationProposal] = []

    rule_based = _rule_based_proposals(query, explain, schema)
    proposals.extend(rule_based)

    if settings.llm_enabled:
        llm_proposals = _llm_proposals(query, explain, schema)
        proposals.extend(llm_proposals)

    return _dedupe_proposals(proposals)


def _rule_based_proposals(
    query: str,
    explain: ExplainResult,
    schema: list[TableInfo],
) -> list[OptimizationProposal]:
    proposals: list[OptimizationProposal] = []
    schema_by_table = {t.table_name: t for t in schema}

    where_columns = _extract_where_columns(query)
    join_columns = _extract_join_columns(query)
    order_columns = _extract_order_by_columns(query)

    for table_name, columns in where_columns.items():
        table = schema_by_table.get(table_name)
        if not table:
            continue
        for col in columns:
            if _index_exists_for_column(table, col):
                continue
            index_name = f"idx_{table_name}_{col}"
            proposals.append(
                OptimizationProposal(
                    proposal_type=ProposalType.CREATE_INDEX,
                    title=f"Add index on {table_name}({col})",
                    description=(
                        f"Query filters on {table_name}.{col} but no supporting index exists. "
                        f"Table has ~{table.row_estimate:,} rows."
                    ),
                    sql=f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index_name} ON {table_name} ({col});",
                    rollback_sql=f"DROP INDEX CONCURRENTLY IF EXISTS {index_name};",
                    risk_level="low",
                    expected_impact="Eliminate sequential scan on filter predicate.",
                    affected_tables=[table_name],
                )
            )

    for left_table, left_col, right_table, right_col in join_columns:
        for table_name, col in [(left_table, left_col), (right_table, right_col)]:
            table = schema_by_table.get(table_name)
            if not table or _index_exists_for_column(table, col):
                continue
            index_name = f"idx_{table_name}_{col}"
            proposals.append(
                OptimizationProposal(
                    proposal_type=ProposalType.CREATE_INDEX,
                    title=f"Add join index on {table_name}({col})",
                    description=f"Join uses {table_name}.{col} without a supporting index.",
                    sql=f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index_name} ON {table_name} ({col});",
                    rollback_sql=f"DROP INDEX CONCURRENTLY IF EXISTS {index_name};",
                    risk_level="low",
                    expected_impact="Speed up nested loop or hash join on join key.",
                    affected_tables=[table_name],
                )
            )

    for table_name, columns in order_columns.items():
        table = schema_by_table.get(table_name)
        if not table:
            continue
        cols_sql = ", ".join(columns)
        index_name = f"idx_{table_name}_{'_'.join(columns)}"
        if any(_index_exists_for_column(table, c) for c in columns):
            continue
        proposals.append(
            OptimizationProposal(
                proposal_type=ProposalType.CREATE_INDEX,
                title=f"Add index for ORDER BY on {table_name}({cols_sql})",
                description="Query sorts rows — index can avoid external sort.",
                sql=f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index_name} ON {table_name} ({cols_sql});",
                rollback_sql=f"DROP INDEX CONCURRENTLY IF EXISTS {index_name};",
                risk_level="low",
                expected_impact="Avoid sort step or enable index-only scan for ordered results.",
                affected_tables=[table_name],
            )
        )

    if explain.uses_seq_scan:
        for table in schema:
            if table.row_estimate > 1000:
                proposals.append(
                    OptimizationProposal(
                        proposal_type=ProposalType.ANALYZE_TABLE,
                        title=f"Refresh statistics on {table.table_name}",
                        description="Sequential scans may worsen with stale table statistics.",
                        sql=f"ANALYZE {table.table_name};",
                        rollback_sql="-- ANALYZE is safe and needs no rollback",
                        risk_level="low",
                        expected_impact="Improve planner cardinality estimates.",
                        affected_tables=[table.table_name],
                    )
                )

    return proposals


def _llm_proposals(
    query: str,
    explain: ExplainResult,
    schema: list[TableInfo],
) -> list[OptimizationProposal]:
    try:
        from openai import OpenAI
    except ImportError:
        return []

    client = OpenAI(api_key=settings.openai_api_key)
    schema_text = json.dumps(
        [
            {
                "table": t.table_name,
                "rows": t.row_estimate,
                "columns": t.columns,
                "indexes": [i.index_def for i in t.indexes],
            }
            for t in schema
        ],
        indent=2,
    )

    prompt = f"""You are a PostgreSQL performance expert. Analyze this slow query and suggest optimizations.

QUERY:
{query}

EXPLAIN PLAN:
{explain.plan_text}

SCHEMA:
{schema_text}

Return a JSON array of proposals. Each object must have:
- proposal_type: "create_index" | "rewrite_query" | "analyze_table"
- title: short title
- description: why this helps
- sql: migration SQL (use CREATE INDEX CONCURRENTLY for indexes)
- rollback_sql: how to undo
- risk_level: low|medium|high
- expected_impact: one sentence
- affected_tables: array of table names

Return ONLY valid JSON array, max 3 proposals."""

    try:
        response = client.chat.completions.create(
            model=settings.openai_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        content = response.choices[0].message.content or "[]"
        content = content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\n?", "", content)
            content = re.sub(r"\n?```$", "", content)
        data = json.loads(content)
    except Exception:
        return []

    proposals: list[OptimizationProposal] = []
    for item in data:
        try:
            proposals.append(
                OptimizationProposal(
                    proposal_type=ProposalType(item["proposal_type"]),
                    title=item["title"],
                    description=item["description"],
                    sql=item["sql"],
                    rollback_sql=item.get("rollback_sql", ""),
                    risk_level=item.get("risk_level", "medium"),
                    expected_impact=item.get("expected_impact", ""),
                    affected_tables=item.get("affected_tables", []),
                )
            )
        except (KeyError, ValueError):
            continue
    return proposals


def _extract_where_columns(query: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for match in re.finditer(
        r"(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+\w*\s*WHERE\s+(.+?)(?:GROUP|ORDER|LIMIT|$)",
        query,
        re.IGNORECASE | re.DOTALL,
    ):
        table = match.group(1).lower()
        where_clause = match.group(2)
        cols = re.findall(r"(?:\w+\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*=", where_clause)
        result.setdefault(table, []).extend(c.lower() for c in cols)

    # Simple pattern: WHERE col = without table alias on single-table queries
    if not result:
        from_match = re.search(r"\bFROM\s+([a-zA-Z_][a-zA-Z0-9_]*)", query, re.IGNORECASE)
        if from_match:
            table = from_match.group(1).lower()
            cols = re.findall(r"\bWHERE\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=", query, re.IGNORECASE)
            if cols:
                result[table] = [c.lower() for c in cols]
    return result


def _extract_join_columns(query: str) -> list[tuple[str, str, str, str]]:
    joins: list[tuple[str, str, str, str]] = []
    pattern = (
        r"JOIN\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+\w+\s+ON\s+"
        r"(?:\w+\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(?:\w+\.)?([a-zA-Z_][a-zA-Z0-9_]*)"
    )
    from_match = re.search(r"\bFROM\s+([a-zA-Z_][a-zA-Z0-9_]*)", query, re.IGNORECASE)
    left_table = from_match.group(1).lower() if from_match else ""

    for match in re.finditer(pattern, query, re.IGNORECASE):
        right_table = match.group(1).lower()
        left_col = match.group(2).lower()
        right_col = match.group(3).lower()
        joins.append((left_table, left_col, right_table, right_col))
    return joins


def _extract_order_by_columns(query: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    order_match = re.search(r"\bORDER\s+BY\s+(.+?)(?:LIMIT|$)", query, re.IGNORECASE | re.DOTALL)
    if not order_match:
        return result
    from_match = re.search(r"\bFROM\s+([a-zA-Z_][a-zA-Z0-9_]*)", query, re.IGNORECASE)
    if not from_match:
        return result
    table = from_match.group(1).lower()
    cols = re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:ASC|DESC)?", order_match.group(1), re.IGNORECASE)
    cols = [c.lower() for c in cols if c.lower() not in ("asc", "desc")]
    if cols:
        result[table] = cols
    return result


def _index_exists_for_column(table: TableInfo, column: str) -> bool:
    col = column.lower()
    for idx in table.indexes:
        if col in idx.index_def.lower():
            return True
    return False


def _dedupe_proposals(proposals: list[OptimizationProposal]) -> list[OptimizationProposal]:
    seen: set[str] = set()
    unique: list[OptimizationProposal] = []
    for p in proposals:
        key = p.sql.strip().lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique
