"""
workflow.py
Generic BI Agent workflow built with LangGraph + LangChain + ChatGroq.
Supports: SQLite, MySQL, PostgreSQL, Snowflake, MSSQL.
"""

from __future__ import annotations
from typing import TypedDict, Any

import pandas as pd
from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, END

import prompts
import utils
import db_connectors


# ─────────────────────────────────────────────────────────────────────────────
# Agent State
# ─────────────────────────────────────────────────────────────────────────────

class AgentState(TypedDict):
    # ── user inputs ──────────────────────────────────────────────────────────
    question: str
    db_type: str                    # sqlite | mysql | postgresql | snowflake | mssql
    db_params: dict                 # connection params dict
    db_schema: str | None           # optional: restrict introspection to this schema

    # ── llm ──────────────────────────────────────────────────────────────────
    groq_api_key: str
    groq_model: str

    # ── internal workflow state ───────────────────────────────────────────────
    database_schemas: str
    query: str
    df: Any                         # pd.DataFrame

    # sql validation
    sql_valid: bool
    sql_error: str
    sql_retries: int
    max_retries: int

    # visualisation
    visualization_request: str
    plotly_code: str
    plotly_exec_globals: dict

    # plotly validation
    plotly_valid: bool
    plotly_error: str
    plotly_retries: int


# ─────────────────────────────────────────────────────────────────────────────
# Node helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_llm(state: AgentState) -> ChatGroq:
    return ChatGroq(
        model=state["groq_model"],
        temperature=0.2,
        api_key=state["groq_api_key"],
    )


def _get_engine(state: AgentState):
    return db_connectors.get_engine(state["db_type"], state["db_params"])


# Node 1 — Schema analyze

def node_discover_schema(state: AgentState) -> AgentState:
    """Find the most relevant tables via keyword matching on INFORMATION_SCHEMA."""
    print("[1] Discovering relevant tables...")
    engine = _get_engine(state)
    schema = state.get("db_schema") or None

    relevant_tables = db_connectors.search_relevant_tables(
        engine, state["question"], schema=schema, max_results=4
    )
    print(f"    → Tables: {relevant_tables}")

    if not relevant_tables:
        # fallback: grab first 4 tables
        relevant_tables = db_connectors.get_all_tables(engine, schema=schema)[:4]
        print(f"    → Fallback tables: {relevant_tables}")

    state["database_schemas"] = db_connectors.build_schema_context(
        engine, relevant_tables, schema=schema
    )
    return state


# Node 2 — SQL Writer

def node_sql_writer(state: AgentState) -> AgentState:
    """Generate a SQL query from the question + discovered schemas."""
    print("[2] Generating SQL...")
    llm = _get_llm(state)
    prompt = ChatPromptTemplate.from_template(prompts.system_prompt_sql_writer)
    chain = prompt | llm

    response = chain.invoke({
        "db_type": state["db_type"].upper(),
        "database_schemas": state["database_schemas"],
        "question": state["question"],
    }).content

    state["query"] = utils.extract_code_block(response, "sql")
    print(f"    → Query:\n{state['query']}\n")
    return state


# Node 3 — SQL Validator / Executor

def node_sql_validator(state: AgentState) -> AgentState:
    """
    Attempt a dry-run validation; if it passes, execute and store DataFrame.
    If it fails, try to auto-fix with the LLM (up to max_retries times).
    """
    print("[3] Validating SQL...")
    engine = _get_engine(state)

    valid, err = db_connectors.validate_query_dry_run(engine, state["query"])

    if valid:
        try:
            df = db_connectors.execute_query(engine, state["query"])
            state["df"] = df
            state["sql_valid"] = True
            state["sql_error"] = ""
            print(f"    → OK  ({len(df)} rows)")
        except Exception as exc:
            valid = False
            err = str(exc)

    if not valid:
        state["sql_retries"] += 1
        state["sql_valid"] = False
        state["sql_error"] = utils.truncate(err)
        print(f"    → FAIL (retry {state['sql_retries']}): {state['sql_error']}")

        # ask LLM to fix
        llm = _get_llm(state)
        prompt = ChatPromptTemplate.from_template(prompts.system_prompt_sql_fixer)
        chain = prompt | llm
        response = chain.invoke({
            "db_type": state["db_type"].upper(),
            "query": state["query"],
            "error_msg": state["sql_error"],
        }).content
        state["query"] = utils.extract_code_block(response, "sql")
        print(f"    → Fixed query:\n{state['query']}\n")

    return state


def _route_after_sql_validation(state: AgentState) -> str:
    if state["sql_valid"] or state["sql_retries"] >= state["max_retries"]:
        return "bi_expert"
    return "sql_validator"


# Node 4 — BI Expert (chooses chart type)
#

def node_bi_expert(state: AgentState) -> AgentState:
    """Decide the best visualisation strategy."""
    print("[4] BI Expert deciding visualisation...")
    llm = _get_llm(state)
    df: pd.DataFrame = state["df"]

    prompt = ChatPromptTemplate.from_template(prompts.system_prompt_bi_expert)
    chain = prompt | llm

    response = chain.invoke({
        "question": state["question"],
        "query": state["query"],
        "df_structure": str(df.dtypes),
        "df_sample": df.head(5).to_string(index=False),
    }).content

    state["visualization_request"] = response
    print(f"    → {response[:120]}...\n")
    return state


# Node 5 — Plotly Code Generator

def node_plotly_generator(state: AgentState) -> AgentState:
    """Generate Plotly Python code to create the visualisation."""
    print("[5] Generating Plotly code...")
    llm = _get_llm(state)
    df: pd.DataFrame = state["df"]

    prompt = ChatPromptTemplate.from_template(prompts.system_prompt_plotly_generator)
    chain = prompt | llm

    response = chain.invoke({
        "visualization_request": state["visualization_request"],
        "df_structure": str(df.dtypes),
        "df_sample": df.head(5).to_string(index=False),
    }).content

    state["plotly_code"] = utils.extract_code_block(response, "python")
    print(f"    → Code snippet:\n{state['plotly_code'][:200]}...\n")
    return state


# Node 6 — Plotly Code Validator / Executor

def node_plotly_validator(state: AgentState) -> AgentState:
    """Execute the generated Plotly code; retry with LLM fix on error."""
    print("[6] Validating Plotly code...")
    df: pd.DataFrame = state["df"]

    try:
        exec_globals: dict = {"df": df}
        exec(state["plotly_code"], exec_globals)  # noqa: S102
        state["plotly_exec_globals"] = exec_globals
        state["plotly_valid"] = True
        state["plotly_error"] = ""
        print("    → OK")
    except Exception as exc:
        state["plotly_retries"] += 1
        state["plotly_valid"] = False
        state["plotly_error"] = utils.truncate(str(exc))
        print(f"    → FAIL (retry {state['plotly_retries']}): {state['plotly_error']}")

        llm = _get_llm(state)
        prompt = ChatPromptTemplate.from_template(prompts.system_prompt_plotly_fixer)
        chain = prompt | llm
        response = chain.invoke({
            "python_code": state["plotly_code"],
            "error_msg": state["plotly_error"],
        }).content
        state["plotly_code"] = utils.extract_code_block(response, "python")

    return state


def _route_after_plotly_validation(state: AgentState) -> str:
    if state["plotly_valid"] or state["plotly_retries"] >= state["max_retries"]:
        return "end"
    return "plotly_validator"


# Build the LangGraph workflow

def build_workflow() -> any:
    wf = StateGraph(state_schema=AgentState)

    wf.add_node("discover_schema",   node_discover_schema)
    wf.add_node("sql_writer",        node_sql_writer)
    wf.add_node("sql_validator",     node_sql_validator)
    wf.add_node("bi_expert",         node_bi_expert)
    wf.add_node("plotly_generator",  node_plotly_generator)
    wf.add_node("plotly_validator",  node_plotly_validator)

    wf.set_entry_point("discover_schema")
    wf.add_edge("discover_schema",  "sql_writer")
    wf.add_edge("sql_writer",       "sql_validator")

    wf.add_conditional_edges(
        "sql_validator",
        _route_after_sql_validation,
        {"bi_expert": "bi_expert", "sql_validator": "sql_validator"},
    )

    wf.add_edge("bi_expert",         "plotly_generator")
    wf.add_edge("plotly_generator",  "plotly_validator")

    wf.add_conditional_edges(
        "plotly_validator",
        _route_after_plotly_validation,
        {"end": END, "plotly_validator": "plotly_validator"},
    )

    return wf.compile()


_app = None


def get_app():
    global _app
    if _app is None:
        _app = build_workflow()
    return _app



# Public entry point

def run_workflow(
    question: str,
    db_type: str,
    db_params: dict,
    groq_api_key: str,
    db_schema: str | None = None,
    groq_model: str = "llama-3.3-70b-versatile",
    max_retries: int = 3,
) -> AgentState:
    initial: AgentState = {
        "question": question,
        "db_type": db_type,
        "db_params": db_params,
        "db_schema": db_schema,
        "groq_api_key": groq_api_key,
        "groq_model": groq_model,
        "database_schemas": "",
        "query": "",
        "df": pd.DataFrame(),
        "sql_valid": False,
        "sql_error": "",
        "sql_retries": 0,
        "max_retries": max_retries,
        "visualization_request": "",
        "plotly_code": "",
        "plotly_exec_globals": {},
        "plotly_valid": False,
        "plotly_error": "",
        "plotly_retries": 0,
    }
    return get_app().invoke(initial)
