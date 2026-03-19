# 🤖 Generic BI Agent — Complete Step-by-Step Guide

> **Stack:** LangGraph · LangChain · ChatGroq · Streamlit · SQLAlchemy · Plotly  
> **Supported Databases:** SQLite · MySQL · PostgreSQL · Snowflake · SQL Server

---

## 1. Project Overview

The Generic BI Agent lets you ask **plain English questions** about your database and automatically receive:

- A correct, dialect-aware **SQL query**
- An executed **result DataFrame**
- An **interactive Plotly chart** or table

The agent uses a **LangGraph agentic loop** with self-healing: if a generated SQL or chart code fails, it automatically asks the LLM to fix it and retries — up to a configurable number of times.

### What makes it "generic"?

Unlike the original Snowflake-only implementation, this agent abstracts all database logic behind a unified `SQLAlchemy` layer. The LLM is instructed with **dialect-specific syntax rules** per database type, so the generated SQL is always valid for your chosen database.

---

## 2. Project Structure

```
bi_agent/
│
├── app.py              # Streamlit UI — all pages, sidebar, result rendering
├── workflow.py         # LangGraph workflow — 6 nodes, conditional retry edges
├── db_connectors.py    # Database abstraction — connect, introspect, execute
├── prompts.py          # All LLM prompt templates (SQL writer, fixer, BI expert, Plotly)
├── utils.py            # Shared helpers (code extraction, text truncation)
└── requirements.txt    # Python dependencies
```

### Responsibility of each file

| File | Responsibility |
|---|---|
| `app.py` | Streamlit pages, sidebar login form, result display, query history |
| `workflow.py` | LangGraph `StateGraph`, 6 nodes, retry routing logic |
| `db_connectors.py` | Build connection URL, test connection, discover tables, execute SQL |
| `prompts.py` | All prompt strings with `{placeholders}` for LLM calls |
| `utils.py` | Extract code blocks from LLM output, truncate error messages |

---

## 3. How It Works — Architecture

The agent runs a **6-node LangGraph workflow** every time a question is submitted:

```
┌─────────────────────────────────────────────────────────────────┐
│                        User Question                            │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
              ┌──────────────────────────┐
              │  Node 1: Schema Discovery │
              │  keyword match → tables  │
              └──────────────┬───────────┘
                             │
                             ▼
              ┌──────────────────────────┐
              │  Node 2: SQL Writer      │
              │  LLM → dialect SQL       │
              └──────────────┬───────────┘
                             │
                             ▼
              ┌──────────────────────────┐
         ┌──► │  Node 3: SQL Validator   │ ◄──┐
         │    │  dry-run + execute       │    │ retry if fails
         │    └──────────────┬───────────┘    │ (up to N times)
         └────────────────── ┘ (on fail) ─────┘
                             │ (on pass)
                             ▼
              ┌──────────────────────────┐
              │  Node 4: BI Expert       │
              │  LLM → chart decision    │
              └──────────────┬───────────┘
                             │
                             ▼
              ┌──────────────────────────┐
              │  Node 5: Plotly Generator│
              │  LLM → Python code       │
              └──────────────┬───────────┘
                             │
                             ▼
              ┌──────────────────────────┐
         ┌──► │  Node 6: Plotly Validator│ ◄──┐
         │    │  exec() code             │    │ retry if fails
         │    └──────────────┬───────────┘    │ (up to N times)
         └────────────────── ┘ (on fail) ─────┘
                             │ (on pass)
                             ▼
              ┌──────────────────────────┐
              │   Interactive Plotly     │
              │   Chart in Streamlit     │
              └──────────────────────────┘
```

### Agent State

All data flows through a single typed dictionary (`AgentState`) that accumulates throughout the graph:

```python
class AgentState(TypedDict):
    question: str          # original user question
    db_type: str           # e.g. "postgresql"
    db_params: dict        # connection credentials
    database_schemas: str  # discovered table schemas (text)
    query: str             # generated SQL
    df: pd.DataFrame       # query result
    sql_valid: bool        # did SQL pass validation?
    sql_retries: int       # how many retries used
    visualization_request: str   # BI Expert's chart decision
    plotly_code: str       # generated Python/Plotly code
    plotly_exec_globals: dict    # namespace after exec()
    plotly_valid: bool
    plotly_retries: int
    ...
```

---


##  Deep Dive: The LangGraph Workflow

### Node 1 — Schema Discovery (`node_discover_schema`)

**What it does:** Finds which tables in your database are most relevant to the question, without needing a pre-built metadata registry.

**How it works:**
1. Extracts keywords from the question (words > 2 characters)
2. Uses `SQLAlchemy inspect()` to list all tables
3. Scores each table by how many keywords appear in its name or column names (table name match = 2 points, column name match = 1 point)
4. Returns the top-scoring tables (default: top 4)
5. Fetches full column definitions for those tables
6. Concatenates them into a `database_schemas` string passed to the LLM

**File:** `db_connectors.py` → `search_relevant_tables()`, `build_schema_context()`

---

### Node 2 — SQL Writer (`node_sql_writer`)

**What it does:** Asks the LLM to write a SQL query for the user's question, given the discovered schema.

**How it works:**
1. Fills `prompts.system_prompt_sql_writer` with `{db_type}`, `{database_schemas}`, `{question}`
2. Calls ChatGroq (`llama-3.3-70b-versatile` by default)
3. Extracts the SQL code block from the response using `utils.extract_code_block()`

**Key prompt instruction:** The prompt tells the LLM the exact dialect rules for each DB (e.g., use `ILIKE` in PostgreSQL/Snowflake, `LIKE` in SQLite/MySQL; use `TOP` in MSSQL instead of `LIMIT`).

---

### Node 3 — SQL Validator (`node_sql_validator`)

**What it does:** Validates the generated SQL with a database dry-run, then executes it to get a DataFrame. If it fails, it asks the LLM to fix it and retries.

**How it works:**
1. Calls `db_connectors.validate_query_dry_run()` which runs:
   - `EXPLAIN <query>` for Snowflake, PostgreSQL, MySQL
   - `EXPLAIN QUERY PLAN <query>` for SQLite
2. If valid → executes the real query → stores result as `state["df"]`
3. If invalid → increments `sql_retries`, asks LLM to fix (`prompts.system_prompt_sql_fixer`), loops back

**Routing logic:**

```python
if sql_valid or sql_retries >= max_retries:
    → go to bi_expert
else:
    → go back to sql_validator (retry loop)
```

---

### Node 4 — BI Expert (`node_bi_expert`)

**What it does:** Examines the question, the SQL, and a preview of the result DataFrame to decide the best visualisation type.

**Output examples:**
- *"A bar chart comparing sales by category. X-axis: category, Y-axis: total_sales."*
- *"A line chart showing revenue over time. X-axis: month, Y-axis: revenue."*
- *"A table is best here since the data has many mixed columns."*

This description is stored in `state["visualization_request"]` and passed to the Plotly Generator.

---

### Node 5 — Plotly Generator (`node_plotly_generator`)

**What it does:** Generates executable Python code that creates a Plotly figure from the DataFrame.

**Rules enforced by the prompt:**
- The DataFrame is pre-loaded as `df` — do not re-load it
- Chart → store in variable `fig`
- Table → store in variable `df_viz`
- Single value / text → store in variable `string_viz_result`
- Do NOT call `fig.show()` (Streamlit renders it separately)

---

### Node 6 — Plotly Validator (`node_plotly_validator`)

**What it does:** Executes the generated Python code in a sandboxed `exec()` call. On success, stores the execution namespace. On failure, asks the LLM to fix and retries.

**How it works:**

```python
exec_globals = {"df": df}
exec(plotly_code, exec_globals)
# exec_globals now contains fig / df_viz / string_viz_result
```

The Streamlit UI then reads these variables from `exec_globals` to render the result.

---

##  Deep Dive: Database Connectors

### Connection URL building (`build_connection_url`)

Each database type maps to a SQLAlchemy dialect URL:

| DB | URL format |
|---|---|
| SQLite | `sqlite:///path/to/file.db` |
| MySQL | `mysql+pymysql://user:pass@host:port/db` |
| PostgreSQL | `postgresql+psycopg2://user:pass@host:port/db` |
| Snowflake | `snowflake://user:pass@account/db/schema?warehouse=X&role=Y` |
| MSSQL | `mssql+pyodbc://user:pass@host:port/db?driver=ODBC+Driver+17+for+SQL+Server` |

### Schema introspection

`SQLAlchemy`'s `inspect()` function provides a universal API across all databases:

```python
insp = inspect(engine)
tables = insp.get_table_names(schema=schema)
columns = insp.get_columns(table_name, schema=schema)
```

This avoids writing database-specific `INFORMATION_SCHEMA` queries for each dialect.

### Dry-run validation

Before executing a potentially expensive or destructive query, the agent runs a validation-only check:

```python
# Snowflake & PostgreSQL & MySQL
EXPLAIN <query>

# SQLite
EXPLAIN QUERY PLAN <query>
```

If this raises an exception, the query is invalid and gets sent back to the LLM fixer.

---

##  Deep Dive: Prompts

All prompts live in `prompts.py` as template strings with `{placeholder}` variables filled at runtime.

### `system_prompt_sql_writer`

The most important prompt. It includes:
- A table of dialect-specific syntax rules (one bullet per DB)
- The discovered schema
- The user question
- Strict instruction to return **only** a `sql` code block

### `system_prompt_sql_fixer`

Minimalist "fix this silently" prompt. Receives the broken query + error message, returns only the corrected SQL. No explanation allowed.

### `system_prompt_bi_expert`

Analytical prompt that receives question + query + DataFrame preview. Returns one short paragraph naming the chart type and which columns to use on each axis.

### `system_prompt_plotly_generator`

Generates Python code. Key constraints:
- `df` is already available — do not load it
- Output variable must be `fig`, `df_viz`, or `string_viz_result`
- Do not call `fig.show()`
- Use professional Plotly templates

### `system_prompt_plotly_fixer`

Same silent-fix pattern as the SQL fixer, adapted for Python/Plotly.

---


*Generic BI Agent · Built with LangGraph, LangChain, ChatGroq, SQLAlchemy, Plotly, and Streamlit*