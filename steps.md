
## 4. Step-by-Step: Installation

### Step 1 — Clone / unzip the project

```bash
unzip bi_agent.zip
cd bi_agent
```

### Step 2 — Create a virtual environment (recommended)

```bash
python -m venv .venv

# Activate on macOS / Linux
source .venv/bin/activate

# Activate on Windows
.venv\Scripts\activate
```

### Step 3 — Install base dependencies

```bash
pip install -r requirements.txt
```

### Step 4 — Install database-specific drivers

Only install the driver for the database you use:

```bash
# SQLite — no extra install needed, it is built into Python

# MySQL
pip install pymysql

# PostgreSQL
pip install psycopg2-binary

# Snowflake
pip install snowflake-sqlalchemy snowflake-connector-python

# SQL Server (requires ODBC Driver 17+ installed on your OS)
pip install pyodbc
```

### Step 5 — Get a Groq API key

1. Go to [https://console.groq.com](https://console.groq.com)
2. Create a free account
3. Navigate to **API Keys** → **Create API Key**
4. Copy the key — it starts with `gsk_`

---

## 5. Step-by-Step: Configuration

### Option A — Environment variable (recommended)

Create a `.env` file in the `bi_agent/` directory:

```bash
GROQ_API_KEY=gsk_your_key_here
```

The app reads it automatically. You can also export it in your shell:

```bash
export GROQ_API_KEY=gsk_your_key_here
```

### Option B — Enter directly in the UI

You can also paste the Groq API key into the sidebar text field at runtime. It is stored in Streamlit session state only — never written to disk.

### No hardcoded secrets

Unlike the original `settings.py` which had credentials in plain text, this version keeps all credentials in the UI session or environment variables only.

---

## 6. Step-by-Step: Running the App

```bash
# Make sure your virtual environment is active
streamlit run app.py
```

Your browser will open automatically at:

```
http://localhost:8501
```

To run on a specific port:

```bash
streamlit run app.py --server.port 8888
```

To make it accessible on your local network (e.g., for team demos):

```bash
streamlit run app.py --server.address 0.0.0.0
```

---

## 7. Step-by-Step: Using the UI

### Step 1 — Select database type

In the **left sidebar**, choose your database from the dropdown:

- SQLite
- MySQL
- PostgreSQL
- Snowflake
- SQL Server (MSSQL)

The sidebar form adapts to show only the relevant fields for your choice.

### Step 2 — Fill in connection credentials

| Database | Required Fields |
|---|---|
| SQLite | File path (or `:memory:` for demo) |
| MySQL | Host, Port, Username, Password, Database |
| PostgreSQL | Host, Port, Username, Password, Database |
| Snowflake | Account ID, Username, Password, Database, Schema, Warehouse, Role |
| SQL Server | Host, Port, Username, Password, Database, ODBC Driver |

### Step 3 — Enter your Groq API key

Paste your `gsk_...` key into the **Groq API Key** field. Select your preferred model (default is `llama-3.3-70b-versatile`).

### Step 4 — Click "Connect"

The app will:
1. Build a SQLAlchemy connection URL
2. Run `SELECT 1` to verify the connection
3. Show a green **● Connected** badge on success
4. List all visible tables in the **Available tables** expander

### Step 5 — Ask a question

Type a natural language question in the main text area. Examples:

```
Show me monthly revenue trends for the last 12 months
What are the top 10 customers by total order value?
Compare sales by product category for this year vs last year
How many new users signed up each week?
```

### Step 6 — Click "Run"

A progress bar shows which node is currently executing. When complete you will see:

- **Metric cards** — rows returned, columns, SQL retries, chart retries
- **Generated SQL** — syntax-highlighted, copy-paste ready
- **Interactive Plotly chart** (or table / metric string if more appropriate)
- **Raw data table** — expandable below the SQL

### Step 7 — Explore history

Previous queries appear in a collapsible **Query History** section at the bottom. Each entry shows the SQL and chart from that session.

---