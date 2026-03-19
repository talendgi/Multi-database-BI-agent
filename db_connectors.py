"""
db_connectors.py
Unified database connection & introspection layer for:
  - SQLite  (for local demo / testing)
  - MySQL
  - PostgreSQL
  - Snowflake
  - SQL Server (MSSQL)
"""

from __future__ import annotations
import re
from typing import Any

import pandas as pd
import sqlalchemy
from sqlalchemy import create_engine, text, inspect


# Connection helpers

DB_TYPES = ["sqlite", "mysql", "postgresql", "snowflake", "mssql"]


def build_connection_url(db_type: str, params: dict) -> str:
    """Return a SQLAlchemy connection URL for the given db_type and params dict."""
    db_type = db_type.lower()

    if db_type == "sqlite":
        path = params.get("database", ":memory:")
        return f"sqlite:///{path}"

    if db_type == "mysql":
        return (
            f"mysql+pymysql://{params['user']}:{params['password']}"
            f"@{params['host']}:{params.get('port', 3306)}/{params['database']}"
        )

    if db_type == "postgresql":
        return (
            f"postgresql+psycopg2://{params['user']}:{params['password']}"
            f"@{params['host']}:{params.get('port', 5432)}/{params['database']}"
        )

    if db_type == "snowflake":
        base = (
            f"snowflake://{params['user']}:{params['password']}"
            f"@{params['account']}/{params['database']}/{params.get('schema', 'PUBLIC')}"
        )
        extras = []
        if params.get("warehouse"):
            extras.append(f"warehouse={params['warehouse']}")
        if params.get("role"):
            extras.append(f"role={params['role']}")
        return base + ("?" + "&".join(extras) if extras else "")

    if db_type == "mssql":
        driver = params.get("driver", "ODBC+Driver+17+for+SQL+Server")
        return (
            f"mssql+pyodbc://{params['user']}:{params['password']}"
            f"@{params['host']}:{params.get('port', 1433)}/{params['database']}"
            f"?driver={driver}"
        )

    raise ValueError(f"Unsupported db_type: {db_type}")


def get_engine(db_type: str, params: dict) -> sqlalchemy.engine.Engine:
    url = build_connection_url(db_type, params)
    connect_args = {}
    if db_type == "sqlite":
        connect_args["check_same_thread"] = False
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


def test_connection(engine: sqlalchemy.engine.Engine) -> tuple[bool, str]:
    """Return (success, message)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "Connection successful ✅"
    except Exception as exc:
        return False, f"Connection failed: {exc}"


# Schema introspection

def get_all_tables(engine: sqlalchemy.engine.Engine, schema: str | None = None) -> list[str]:
    """Return list of table names visible to the current user."""
    insp = inspect(engine)
    try:
        return insp.get_table_names(schema=schema)
    except Exception:
        return []


def get_table_schema_str(
    engine: sqlalchemy.engine.Engine,
    table_name: str,
    schema: str | None = None,
) -> str:
    """Return a human-readable schema string for a single table."""
    insp = inspect(engine)
    try:
        cols = insp.get_columns(table_name, schema=schema)
    except Exception as exc:
        return f"-- Could not introspect {table_name}: {exc}"

    full_name = f"{schema}.{table_name}" if schema else table_name
    lines = [f"Table: {full_name}", "Columns:"]
    for col in cols:
        nullable = "NULLABLE" if col.get("nullable", True) else "NOT NULL"
        col_type = str(col["type"])
        lines.append(f"  {col['name']} ({col_type}, {nullable})")
    return "\n".join(lines)


def search_relevant_tables(
    engine: sqlalchemy.engine.Engine,
    question: str,
    schema: str | None = None,
    max_results: int = 3,
) -> list[str]:
    """
    Keyword-match question tokens against table & column names.
    Returns up to max_results table names ranked by relevance score.
    """
    keywords = [
        w.strip("?.,!\"'").lower()
        for w in question.split()
        if len(w.strip("?.,!\"'")) > 2
    ] or question.lower().split()

    all_tables = get_all_tables(engine, schema=schema)
    insp = inspect(engine)
    scores: dict[str, int] = {}

    for tbl in all_tables:
        score = 0
        tbl_lower = tbl.lower()
        for kw in keywords:
            if kw in tbl_lower:
                score += 2
        try:
            cols = insp.get_columns(tbl, schema=schema)
            for col in cols:
                col_lower = col["name"].lower()
                for kw in keywords:
                    if kw in col_lower:
                        score += 1
        except Exception:
            pass
        if score > 0:
            scores[tbl] = score

    ranked = sorted(scores, key=lambda t: scores[t], reverse=True)
    return ranked[:max_results]


def build_schema_context(
    engine: sqlalchemy.engine.Engine,
    table_names: list[str],
    schema: str | None = None,
) -> str:
    """Concatenate schema strings for a list of tables."""
    parts = [get_table_schema_str(engine, t, schema=schema) for t in table_names]
    return "\n\n---------------\n\n".join(parts)


# Query execution

def execute_query(engine: sqlalchemy.engine.Engine, query: str) -> pd.DataFrame:
    """Run a SQL query and return a pandas DataFrame."""
    with engine.connect() as conn:
        result = conn.execute(text(query))
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def validate_query_dry_run(engine: sqlalchemy.engine.Engine, query: str) -> tuple[bool, str]:
    """
    Try to validate / explain the query without full execution.
    Returns (valid: bool, error_message: str).
    """
    dialect = engine.dialect.name
    try:
        with engine.connect() as conn:
            if dialect == "snowflake":
                conn.execute(text(f"EXPLAIN {query}"))
            elif dialect in ("postgresql", "psycopg2"):
                conn.execute(text(f"EXPLAIN {query}"))
            elif dialect in ("mysql", "pymysql"):
                conn.execute(text(f"EXPLAIN {query}"))
            elif dialect == "sqlite":
                conn.execute(text(f"EXPLAIN QUERY PLAN {query}"))
            else:
                # fallback: just compile with SQLAlchemy
                conn.execute(text(query))
        return True, ""
    except Exception as exc:
        return False, str(exc)
