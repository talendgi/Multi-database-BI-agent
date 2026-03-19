"""
app.py  —  Generic BI Agent  |  Streamlit UI
Supports: SQLite · MySQL · PostgreSQL · Snowflake · MSSQL
"""

from __future__ import annotations
import os
import traceback

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import db_connectors
import workflow as wf_module

# Page config  ( Streamlit call)
st.set_page_config(
    page_title="Generic BI Agent",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS
st.markdown(
    """
    <style>
    /* ── Sidebar header ── */
    [data-testid="stSidebar"] h1 {font-size: 1.3rem; margin-bottom: 0.25rem;}

    /* ── Main header ── */
    .bi-header {
        background: linear-gradient(135deg, #273FF5 0%, #16213e 50%, #104794 100%);
        border-radius: 12px;
        padding: 1.8rem 2.2rem 1.4rem;
        margin-bottom: 1.5rem;
        color: white;
    }
    .bi-header h1 {margin: 0; font-size: 2rem; font-weight: 700;}
    .bi-header p  {margin: 0.4rem 0 0; opacity: 0.8; font-size: 0.95rem;}

    /* ── Status badges ── */
    .badge-lightblue {background:#4349B5; color:#fff; border-radius:6px;
                  padding:2px 10px; font-size:0.8rem; font-weight:600;}
    .badge-blue   {background:#3444A3; color:#fff; border-radius:6px;
                  padding:2px 10px; font-size:0.8rem; font-weight:600;}

    /* ── Metric cards ── */
    .metric-card {
        background: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        text-align: center;
    }
    .metric-card .val  {font-size: 1.9rem; font-weight: 700; color: #0f3460;}
    .metric-card .label{font-size: 0.8rem; color: #6c757d; margin-top: 0.15rem;}

    /* ── Query code box ── */
    .query-box {border-radius: 8px; border: 1px solid #ced4da;}

    /* ── Step label ── */
    .step-label {font-size: 0.75rem; font-weight: 600; color: #6c757d;
                 text-transform: uppercase; letter-spacing: 0.08em;}

    /* ── Wide dataframe ── */
    .stDataFrame {width: 100% !important;}

    /* ── Input sizing ── */
    .stTextInput input, .stTextArea textarea {font-size: 0.95rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

# Session state init
def _init_state():
    defaults = {
        "connected": False,
        "engine": None,
        "db_type": None,
        "db_params": {},
        "db_schema": None,
        "groq_api_key": "",
        "groq_model": "llama-3.3-70b-versatile",
        "history": [],          # list of result dicts
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

_init_state()

# ── SIDEBAR  
with st.sidebar:
    st.markdown("## 🔌 Database Connection")
    st.divider()
    # st.markdown(background_color="#527CBF")

    # ── Database type picker ──────────────────────────────────────────────────
    db_type = st.selectbox(
        "Database type",
        options=["mysql", "sqlite",  "postgresql", "snowflake", "mssql"],
        format_func=lambda x: {
            "mysql": "MySQL",
            "sqlite": "SQLite",
            "postgresql": "PostgreSQL",
            "snowflake": "Snowflake",
            "mssql": "SQL Server (MSSQL)",
        }[x],
    )

    st.markdown("---")
    params: dict = {}

    # ── Connection form — adapt fields per DB ────────────────────────────────
    if db_type == "sqlite":
        params["database"] = st.text_input(
            "Database file path",
            value=":memory:",
            help="Use :memory: for in-memory demo, or a .db file path.",
        )

    elif db_type == "mysql":
        params["host"]     = st.text_input("Host", value="localhost")
        params["port"]     = st.number_input("Port", value=3306, step=1)
        params["user"]     = st.text_input("Username")
        params["password"] = st.text_input("Password", type="password")
        params["database"] = st.text_input("Database name")

    elif db_type == "postgresql":
        params["host"]     = st.text_input("Host", value="localhost")
        params["port"]     = st.number_input("Port", value=5432, step=1)
        params["user"]     = st.text_input("Username")
        params["password"] = st.text_input("Password", type="password")
        params["database"] = st.text_input("Database name")

    elif db_type == "snowflake":
        params["account"]   = st.text_input("Account identifier", help="e.g. xy12345.us-east-1")
        params["user"]      = st.text_input("Username")
        params["password"]  = st.text_input("Password", type="password")
        params["database"]  = st.text_input("Database")
        params["schema"]    = st.text_input("Schema", value="PUBLIC")
        params["warehouse"] = st.text_input("Warehouse")
        params["role"]      = st.text_input("Role (optional)")

    elif db_type == "mssql":
        params["host"]     = st.text_input("Host / Server name")
        params["port"]     = st.number_input("Port", value=1433, step=1)
        params["user"]     = st.text_input("Username")
        params["password"] = st.text_input("Password", type="password")
        params["database"] = st.text_input("Database name")
        params["driver"]   = st.text_input("ODBC Driver", value="ODBC+Driver+17+for+SQL+Server")

    # ── Optional schema/schema filter ────────────────────────────────────────
    if db_type not in ("sqlite", "snowflake"):
        schema_filter = st.text_input(
            "Schema filter (optional)",
            help="Restrict table discovery to this schema.",
        )
    else:
        schema_filter = params.get("schema", None)

    st.markdown("---")

    # ── Groq credentials ──────────────────────────────────────────────────────
    st.markdown("## 🤖 LLM Settings")
    groq_key = st.text_input(
        "Groq API Key",
        type="password",
        value=st.session_state.groq_api_key or os.getenv("GROQ_API_KEY", ""),
        help="Get a free key at console.groq.com",
    )
    groq_model = st.selectbox(
        "Model",
        options=[
            "llama-3.3-70b-versatile",
            "llama-3.1-70b-versatile",
            "mixtral-8x7b-32768",
            "gemma2-9b-it",
        ],
        index=0,
    )

    st.markdown("---")

    # ── Connect button 
    if st.button("🔗 Connect", use_container_width=True, type="primary"):
        if not groq_key:
            st.error("Please enter your Groq API key.")
        else:
            with st.spinner("Connecting..."):
                try:
                    engine = db_connectors.get_engine(db_type, params)
                    ok, msg = db_connectors.test_connection(engine)
                    if ok:
                        st.session_state.update({
                            "connected": True,
                            "engine": engine,
                            "db_type": db_type,
                            "db_params": params,
                            "db_schema": schema_filter or None,
                            "groq_api_key": groq_key,
                            "groq_model": groq_model,
                        })
                        st.success(msg)
                    else:
                        st.error(msg)
                except Exception as exc:
                    st.error(f"Error: {exc}")

    # ── Connection status indicator 
    if st.session_state.connected:
        st.markdown(
            f'<span class="badge-lightblue">● Connected — {st.session_state.db_type.upper()}</span>',
            unsafe_allow_html=True,
        )

        # List available tables
        with st.expander("📋 Available tables", expanded=False):
            try:
                tables = db_connectors.get_all_tables(
                    st.session_state.engine,
                    schema=st.session_state.db_schema,
                )
                if tables:
                    for t in tables:
                        st.markdown(f"- `{t}`")
                else:
                    st.info("No tables found.")
            except Exception as exc:
                st.warning(f"Could not list tables: {exc}")

        if st.button("🔌 Disconnect", use_container_width=True):
            st.session_state.update({
                "connected": False,
                "engine": None,
            })
            st.rerun()
    else:
        st.markdown(
            '<span class="badge-blue">● Not connected</span>',
            unsafe_allow_html=True,
        )

# 
# ── MAIN AREA 

st.markdown(
    """
    <div class="bi-header">
      <h1>🤖 Generic BI Agent</h1>
      <p>Ask natural-language questions about your data — the agent generates SQL,
         executes it, and creates interactive Plotly visualisations automatically.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ── Guard: must be connected ──────────────────────────────────────────────────
if not st.session_state.connected:
    st.info("👈 Connect to a database to get started.")
    st.stop()


# Question input

st.markdown("### 💬 Ask a Question")

col_q, col_btn = st.columns([5, 1])
with col_q:
    question = st.text_area(
        label="Your question",
        label_visibility="collapsed",
        placeholder=(
            "e.g.  Show me monthly revenue trends for the last 12 months\n"
            "      What are the top 10 customers by order value?\n"
            "      Compare sales by product category"
        ),
        height=90,
        key="question_input",
    )

with col_btn:
    st.markdown("<br>", unsafe_allow_html=True)
    run_btn = st.button("▶ Run", use_container_width=True, type="primary")

# Advanced options
with st.expander("⚙️ Advanced options", expanded=False):
    max_retries = st.slider("Max LLM retries on error", min_value=1, max_value=5, value=3)
    show_debug = st.checkbox("Show debug / intermediate output", value=False)

# Run workflow
if run_btn:
    if not question.strip():
        st.warning("Please enter a question.")
        st.stop()

    progress_placeholder = st.empty()
    result_placeholder   = st.container()

    steps = [
        "🔍 Discovering relevant tables...",
        "✍️  Writing SQL query...",
        "✅  Validating & executing SQL...",
        "📊  BI Expert deciding chart type...",
        "🐍  Generating Plotly code...",
        "🎨  Rendering visualisation...",
    ]
    progress_bar = progress_placeholder.progress(0, text=steps[0])

    def update_progress(i: int):
        frac = min(i / len(steps), 1.0)
        progress_placeholder.progress(frac, text=steps[min(i, len(steps) - 1)])

    try:
        update_progress(0)
        final_state = wf_module.run_workflow(
            question      = question.strip(),
            db_type       = st.session_state.db_type,
            db_params     = st.session_state.db_params,
            groq_api_key  = st.session_state.groq_api_key,
            db_schema     = st.session_state.db_schema,
            groq_model    = st.session_state.groq_model,
            max_retries   = max_retries,
        )
        update_progress(len(steps))
        progress_placeholder.empty()

        # ── Store in history 
        st.session_state.history.insert(0, {
            "question": question.strip(),
            "state": final_state,
        })

    except Exception as exc:
        progress_placeholder.empty()
        st.error(f"Workflow error: {exc}")
        if show_debug:
            st.code(traceback.format_exc())
        st.stop()

# Display latest result
if st.session_state.history:
    latest = st.session_state.history[0]
    state  = latest["state"]

    st.divider()
    st.markdown(f"### 🔎 Results for: *{latest['question']}*")

    # ── Top metrics row ───────────────────────────────────────────────────────
    df: pd.DataFrame = state.get("df", pd.DataFrame())
    m1, m2, m3, m4 = st.columns(4)

    def _metric(col, val, label):
        col.markdown(
            f'<div class="metric-card"><div class="val">{val}</div>'
            f'<div class="label">{label}</div></div>',
            unsafe_allow_html=True,
        )

    _metric(m1, len(df), "Rows returned")
    _metric(m2, len(df.columns) if not df.empty else "—", "Columns")
    _metric(m3, state["sql_retries"], "SQL retries")
    _metric(m4, state["plotly_retries"], "Chart retries")

    st.markdown("<br>", unsafe_allow_html=True)

    # ── Two-column layout: query | visualisation ──────────────────────────────
    left, right = st.columns([4, 6])

    with left:
        st.markdown('<p class="step-label">Generated SQL</p>', unsafe_allow_html=True)
        st.code(state.get("query", "— no query —"), language="sql")

        if not df.empty:
            with st.expander("📄 Raw data table", expanded=False):
                st.dataframe(df, use_container_width=True)

        if show_debug:
            with st.expander("🔬 Debug info"):
                st.markdown(f"**SQL valid:** {state['sql_valid']}")
                st.markdown(f"**SQL error:** {state.get('sql_error','')}")
                st.markdown(f"**BI decision:** {state.get('visualization_request','')}")
                st.markdown("**Plotly code:**")
                st.code(state.get("plotly_code", ""), language="python")

    with right:
        st.markdown('<p class="step-label">Visualisation</p>', unsafe_allow_html=True)

        exec_globals = state.get("plotly_exec_globals", {})
        fig            = exec_globals.get("fig", None)
        df_viz         = exec_globals.get("df_viz", None)
        string_result  = exec_globals.get("string_viz_result", None)

        if fig is not None:
            st.plotly_chart(fig, use_container_width=True)

        elif df_viz is not None:
            st.dataframe(df_viz, use_container_width=True)

        elif string_result is not None:
            st.info(str(string_result))

        elif df.empty:
            st.warning("No data returned for this query.")

        else:
            # Fallback: show generic bar/line based on DataFrame shape
            st.info("Visualisation could not be rendered — showing raw data instead.")
            st.dataframe(df, use_container_width=True)

# ─────────────────────────────────────────────────────────────────────────────
# Chat History (collapsible)
# ─────────────────────────────────────────────────────────────────────────────
if len(st.session_state.history) > 1:
    st.divider()
    st.markdown("### 🕐 Query History")
    for i, item in enumerate(st.session_state.history[1:], start=2):
        with st.expander(f"#{i} — {item['question']}", expanded=False):
            past = item["state"]
            st.code(past.get("query", ""), language="sql")
            past_df = past.get("df", pd.DataFrame())
            if not past_df.empty:
                st.dataframe(past_df.head(10), use_container_width=True)
            past_fig = past.get("plotly_exec_globals", {}).get("fig", None)
            if past_fig:
                st.plotly_chart(past_fig, use_container_width=True)

# ─────────────────────────────────────────────────────────────────────────────
# Footer
# ─────────────────────────────────────────────────────────────────────────────
st.divider()
st.markdown(
    "<small style='color:#999;'>Generic BI Agent · LangGraph · LangChain · ChatGroq · Plotly · Streamlit</small>",
    unsafe_allow_html=True,
)
