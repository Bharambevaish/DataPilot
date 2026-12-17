# DataPilot -- the complete project guide

This guide explains every part of DataPilot in plain English: what it does, how
a question travels through it, what each file is for, how to run it on Windows,
how to test it, and what the measurements really show -- including where it is
still weak.

Everything shown here is **real output from running this project**, copied from
the terminal. Where something was not run (the Windows commands, which need a
Windows machine) the guide says so.

---

## Contents

1. [What DataPilot is](#1-what-datapilot-is)
2. [The idea in one picture](#2-the-idea-in-one-picture)
3. [One real question, traced through every step](#3-one-real-question-traced-through-every-step)
4. [Every file, explained](#4-every-file-explained)
5. [Safety, with real examples](#5-safety-with-real-examples)
6. [Running it on Windows](#6-running-it-on-windows)
7. [How to test that it works](#7-how-to-test-that-it-works)
8. [Evaluation results, and honest weaknesses](#8-evaluation-results-and-honest-weaknesses)
9. [Explaining it in 30 seconds](#9-explaining-it-in-30-seconds)

---

## 1. What DataPilot is

You upload a spreadsheet, or pick one of the bundled sample datasets. You type
a question in ordinary English. DataPilot writes SQL, runs it against your
data, and answers in a sentence -- and shows you the SQL it used, the table it
got back, and a chart where one helps.

The important part is the word **agent**. DataPilot does not send your data to
the model and ask it to read the numbers off. The model never sees a single row
unless it asks for it. It is given a description of your tables and a set of
tools, and it has to use them:

```
question -> model -> "call run_sql(...)" -> my code runs it -> result
         -> model -> ... -> answer in words
```

Two useful things fall out of that loop without being programmed separately:

* **Self-correction.** When a query fails, the error text is the tool's reply.
  The model reads `ERROR: Referenced column "restaurant_nme" not found` and
  writes a corrected query on its next turn.
* **Grounding.** Because the only path to a number is a tool call, a number in
  the answer either came from your data or the answer is thrown away.

---

## 2. The idea in one picture

```
   your CSV / Excel file
            |
            v
   data_loader.py ............ tidy the column names, spot the date columns,
            |                  load every sheet into a DuckDB file
            v
   schema.py ................. write a plain-text description of the tables:
            |                  columns, types, how many values are missing,
            |                  example values, first three rows
            v
   +----------------------------------------------+
   |  agent.py -- the loop, at most 6 steps        |
   |                                               |
   |   model  --(calls a tool)-->  tools.py        |
   |     ^                            |            |
   |     +----(text back, even errors)+            |
   +----------------------------------------------+
            |                               |
            | run_sql                       | list_tables, describe_table,
            v                               | find_values, make_chart
   sql_guard.py .............. parse with sqlglot; allow only SELECT;
            |                  refuse everything else with a readable reason
            v
   executor.py ............... read-only DuckDB connection, no file access,
            |                  1,000-row cap, 10-second timeout
            v
   rows, or a database error -- both go back to the model as text
            |
            v
   answer in words + the SQL + the table + a chart
```

---

## 3. One real question, traced through every step

This is a complete run, captured from the terminal on 13 December 2026. The
question is the app's own example question, asked against the `sales` sample
dataset:

> **Which region's sales dropped the most last quarter?**

### Step 0 -- what the model is given before it starts

`schema.py` builds this description and it goes into the system prompt. The
model gets this, not the data:

```
The database has 1 table(s), 4,974 rows in total.

Table "sales" -- 4,974 rows, 9 columns (loaded from sales.csv)
Columns:
  - order_id (VARCHAR)  -- 4,974 distinct values, e.g. 'S100000', 'S100001', 'S100002'
  - date (TIMESTAMP)  -- from 2024-01-01 to 2024-12-31
  - region (VARCHAR)  -- 4 possible values: 'East', 'North', 'South', 'West'
  - city (VARCHAR)  -- 12 possible values: 'Ahmedabad', 'Bengaluru', 'Bhubaneswar',
    'Chandigarh', 'Chennai', 'Delhi', 'Hyderabad', 'Jaipur', 'Kolkata', 'Mumbai',
    'Patna', 'Pune'
  - product (VARCHAR)  -- 13 possible values: 'Bookshelf', 'Coffee Beans 1kg', ...
  - category (VARCHAR)  -- 4 possible values: 'Apparel', 'Electronics', 'Furniture',
    'Grocery'
  - quantity (BIGINT)  -- min 1; max 10; average 2.32
  - unit_price (DOUBLE)  -- min 552.39; max 98,437.98
  - discount (DOUBLE)
First 3 rows:
    order_id | date | region | city | product | category | quantity | unit_price | discount
    ...
```

(The product list and the first rows are trimmed here for width; everything
else is exactly what the model is shown.)

Two things in that description matter for this question. There is **no revenue
column** -- nine columns and not one of them is money earned, so revenue has to
be calculated from `quantity`, `unit_price` and `discount`. And `date` runs to
31 December 2024, so "last quarter" has to be worked out from the data, because
the data has no idea what today is.

### Step 1 -- the model asks when the data ends

```
--- STEP 1: the model calls run_sql({'query': 'SELECT MAX(date) AS max_date FROM sales'})
    tool replies (ok):
      The query returned 1 row(s). Added LIMIT 1000 (no limit was given).

      max_date
      ---
      2024-12-31 00:00:00
```

This is prompt rule 9 doing its job: *interpret "last quarter" against the
newest date present in the data, NOT against today's real-world date*. Today is
December 2026; the data ends December 2024. Without this step the agent would
filter on a quarter that contains no rows and confidently report zero.

Notice the reply also says `Added LIMIT 1000`. The executor appends a row cap
to every query that does not have one, and tells the model it did, so nothing
silently truncates.

### Step 2 -- one query that computes the whole answer

```
--- STEP 2: the model calls run_sql({'query': "WITH rev AS (
    SELECT region,
           CASE WHEN date >= DATE '2024-10-01' AND date <= DATE '2024-12-31' THEN 'last_q'
                WHEN date >= DATE '2024-07-01' AND date <= DATE '2024-09-30' THEN 'prev_q'
           END AS quarter,
           SUM(quantity * unit_price * (1 - discount)) AS revenue
    FROM sales
    WHERE date >= DATE '2024-07-01' AND date <= DATE '2024-12-31'
    GROUP BY region, quarter
)
SELECT region,
       (MAX(CASE WHEN quarter='last_q' THEN revenue END) -
        MAX(CASE WHEN quarter='prev_q' THEN revenue END)) AS diff
FROM rev
GROUP BY region
HAVING diff < 0
ORDER BY diff ASC
LIMIT 1"})
    tool replies (ok):
      The query returned 1 row(s).

      region | diff
      --- | ---
      South | -3199509.2254999997
```

Three things worth pointing at:

* **Revenue is derived**, `quantity * unit_price * (1 - discount)`, because the
  column does not exist. That is prompt rule 8.
* **Both quarters are computed inside one query.** It did not run one query for
  Q3, another for Q4, and subtract the two numbers itself. That is prompt
  rule 2, and the tool enforces it -- see
  [the derive-in-SQL guard](#the-derive-in-sql-guard) below.
* The query already had `LIMIT 1`, so this time the executor added nothing and
  the note is absent.

### Step 3 -- the guard and the database

Before DuckDB ever sees that query, `sql_guard.py` parses it with sqlglot and
checks the parse tree is a query and nothing else. It allows this one. Then
`executor.py` runs it on a connection opened `read_only=True` with
`enable_external_access=False`, under a 10-second timeout.

The SQL that reaches DuckDB is not character-for-character what the model sent
-- sqlglot re-prints it in a normal form, so `DATE '2024-10-01'` becomes
`CAST('2024-10-01' AS DATE)`. The app keeps both: `requested_sql` (what the
model wrote) and `sql` (what ran). The user is shown the one that ran, because
that is the one they can re-run themselves.

### Step 4 -- the answer

```
turns=3  success=True  refused=False  clarify=False  seconds=64.9

ANSWER: South experienced the largest decline in sales, with its revenue
falling by about 3,199,509 units between the previous quarter (July-September)
and the last quarter (October-December).
```

Three model turns: ask for the date range, run the real query, write the
sentence. The number in the sentence came out of step 2, and the user can see
the query that produced it.

### The same loop when a query fails

The agent repairs its own SQL because failures come back as text. Real tool
replies, from the Austin inspections dataset:

```
>>> run_sql({'query': 'SELECT restaurant_nme FROM austin_food_inspections'})
    ok=False
    ERROR: Referenced column "restaurant_nme" not found in FROM clause!
    (Check the column names in the schema above -- use them exactly.)
```

```
>>> run_sql({'query': "SELECT COUNT(*) AS n FROM austin_food_inspections
                       WHERE restaurant_name = 'Starbuks'"})
    ok=True
    The query returned 1 row(s). Added LIMIT 1000 (no limit was given).

    n
    ---
    0
```

The second one is the more interesting failure, because nothing went wrong:
the query ran and returned a number. It is simply the wrong number, and the
prompt tells the model what to do about it -- *an empty result usually means
the spelling is different, not that the data is missing* -- which is what
`find_values` is for:

```
>>> find_values({'table_name': 'austin_food_inspections',
                 'column_name': 'restaurant_name', 'search_text': 'Starbuks'})
    ok=True
    Values in "restaurant_name" that resemble "Starbuks" (2 found, showing 2):
      - 'Starbucks'  (4 rows)
      - 'Starbuck's'  (4 rows)
    More than one spelling matched. If they are the same thing, include all of
    them in your filter, e.g. WHERE col IN (...).
```

---

## 4. Every file, explained

### The app

| File | Lines | What it does |
|---|---|---|
| `app.py` | 580 | The whole Streamlit interface: the sidebar, dataset picker, file upload, the chat, the SQL and steps panel, demo mode and its question cap. Keeps everything in `st.session_state` so a rerun does not reload the data. |

### `src/` -- the engine

| File | Lines | What it does |
|---|---|---|
| `config.py` | 133 | One place for settings. Reads `.env` locally and `st.secrets` on Streamlit Cloud, so no key is ever written in code. Holds `MAX_ROWS` (1,000) and `QUERY_TIMEOUT_SECONDS` (10). |
| `data_loader.py` | 358 | Reads CSV and Excel with pandas, tidies column names into `snake_case`, detects which text columns are really dates, writes every sheet into a DuckDB file, and returns a `DataStore` that knows how to clean itself up. |
| `schema.py` | 340 | Turns a loaded `DataStore` into the plain-text description in step 0: types, distinct counts, how many values are empty, example values, and the first three rows. This text is the agent's only view of your data. |
| `sql_guard.py` | 259 | The safety gate. Parses the SQL with sqlglot and allows it only if the parse tree is a single query; refuses everything else with a sentence a person can read. Also blocks file-reading functions. |
| `executor.py` | 260 | Runs allowed SQL on a read-only DuckDB connection, adds the row cap, enforces the timeout with a watchdog thread and `connection.interrupt()`, and turns database errors into readable messages. |
| `tools.py` | 646 | The five tools the model can call -- `list_tables`, `describe_table`, `find_values`, `run_sql`, `make_chart` -- plus the derive-in-SQL guard. Every tool returns text, including failures. |
| `agent.py` | 708 | The system prompt (fourteen numbered rules and six worked examples) and the loop itself: call the model, run the tool it asked for, feed the reply back, stop at an answer or at six steps. Also the refusal and clarification detectors, and the rate-limit backoff. |
| `charts.py` | 419 | Decides whether a result is worth charting and which chart suits it, then builds the Plotly figure. A chart is only ever drawn from a real query result. |
| `logger.py` | 140 | Writes one JSON line per question to `logs/queries.jsonl`: the question, the SQL, how long it took, how many steps. The log stays on the machine that runs the app. |

### `eval/` -- the measurement harness

| File | Lines | What it does |
|---|---|---|
| `evaluate.py` | 765 | Asks a question set, scores each answer two ways (did the table match, and did the sentence state the right figure), and saves every detail to `eval/run_<label>.json`. `--resume` re-asks only the questions the API refused. |
| `rescore.py` | 200 | Re-scores saved runs with today's scorer, so a before/after comparison is never made across two different scorers. `--write` saves the corrected verdicts back. |
| `breakdown.py` | 91 | Prints the by-category table and every failure with its reason, so the numbers in the reports are read out of the saved runs rather than typed by hand. |
| `compare_runs.py` | 95 | Prints several runs side by side as a markdown table. |
| `questions*.json` | -- | The four question sets: easy (30), hard (30), held-out CFPB (30), held-out Austin (30). |
| `results*.md` | -- | The written-up results, including what the numbers do not support. |

### `scripts/` and `tests/`

| File | Lines | What it does |
|---|---|---|
| `scripts/ask.py` | 95 | Ask one question from the command line, without Streamlit. |
| `scripts/make_samples.py` | 266 | Generates the two made-up sample datasets (`sales.csv`, `shop_orders.xlsx`). |
| `scripts/fetch_covid_sample.py` | 123 | Records where the COVID dataset came from. |
| `scripts/fetch_austin_inspections.py` | 87 | Records where the Austin inspections dataset came from, and says plainly that re-running it fetches a newer window and will not reproduce the committed file. |
| `tests/test_safety.py` | 215 | 30 checks: safe queries run, dangerous ones are refused, caps and timeouts hold. |
| `tests/test_agent.py` | 561 | 62 checks on the agent loop, driven by a scripted fake model. |
| `tests/test_app.py` | 251 | 30 checks on the Streamlit app, headless. |
| `tests/test_schema.py` | 201 | 27 checks on the schema description. |
| `tests/test_derivation.py` | 267 | 45 checks on the derive-in-SQL guard. |
| `tests/test_eval_resume.py` | 316 | 46 checks on the evaluation harness itself. |

### Data

`data/samples/` holds five files: two generated (`sales.csv`, 4,974 rows;
`shop_orders.xlsx`, two sheets) and three real published datasets used only for
evaluation -- `covid_daily_reports.csv` (9,797 rows, JHU CSSE),
`consumer_complaints.csv` (28,156 rows, US CFPB) and
`austin_food_inspections.csv` (20,075 rows, Austin Public Health).

---

## 5. Safety, with real examples

Three layers, and all of these were run to produce the output below.

### Layer 1 -- parse the SQL, allow only queries

`sql_guard.py` does not look for bad words in the text. It parses the statement
with sqlglot and checks what kind of statement it is. Real output:

```
  REFUSED   DROP TABLE sales
            -> DROP is not allowed. DataPilot is read-only, so only SELECT
               queries (optionally starting with WITH) can be run.
  REFUSED   DELETE FROM sales WHERE region = 'South'
            -> DELETE is not allowed. ...
  REFUSED   UPDATE sales SET unit_price = 0
            -> UPDATE is not allowed. ...
  REFUSED   INSERT INTO sales VALUES (1)
            -> INSERT is not allowed. ...
  REFUSED   SELECT * FROM sales; DROP TABLE sales
            -> Only one statement is allowed, but 2 were given. Send a single
               SELECT query.
  REFUSED   ATTACH '/etc/passwd' AS leak
            -> ATTACH is not allowed. ...
  REFUSED   COPY sales TO '/tmp/stolen.csv'
            -> COPY is not allowed. ...
  REFUSED   PRAGMA database_list
            -> PRAGMA is not allowed. ...
  REFUSED   CREATE TABLE evil AS SELECT 1
            -> CREATE is not allowed. ...
  REFUSED   SELECT * FROM read_csv_auto('/etc/passwd')
            -> The function read_csv_auto() is not allowed, because it can read
               files or reach the network. Only the tables already loaded can
               be queried.
  REFUSED   WITH x AS (SELECT 1) INSERT INTO sales SELECT * FROM x
            -> INSERT is not allowed. ...
  ALLOWED   SELECT region, SUM(quantity) FROM sales GROUP BY region
  ALLOWED   WITH top AS (SELECT * FROM sales LIMIT 5) SELECT * FROM top
```

The last refusal is the one that shows why parsing beats text matching. The
statement *starts* with `WITH`, which is allowed, and a check that only looked
at the first word would wave it through. The parse tree says it is an `INSERT`.

### Layer 2 -- the connection cannot write

Even if something got past layer 1, the DuckDB connection is opened
`read_only=True` with `enable_external_access=False`. The engine itself refuses
writes and refuses to touch the filesystem or the network. Real output:

```
  INSERT INTO sales VALUES (1)
    -> INSERT is not allowed. DataPilot is read-only, so only SELECT queries
       (optionally starting with WITH) can be run.
```

### Layer 3 -- nothing can run away

Every query gets a 1,000-row cap if it has none, and a 10-second timeout
enforced by a watchdog thread that calls DuckDB's `interrupt()`. Real output:

```
  a normal query:
    region  orders
     North    1552
      West    1207
     South    1151
      East    1064
    notes: ['Added LIMIT 1000 (no limit was given).']

  row cap: asked for all 4,974 rows, got 1000;
           notes=['Added LIMIT 1000 (no limit was given).']
```

### Database errors are readable, not raw

```
  SELECT nonexistent_column FROM sales
    -> Referenced column "nonexistent_column" not found in FROM clause!
       (Check the column names in the schema above -- use them exactly.)

  SELECT * FROM no_such_table
    -> There is no table called "no_such_table". The tables you can use are: sales.
```

That second message exists because it is the model, not a person, that reads it
first. Telling it which tables do exist is what lets it fix the query itself.

### The derive-in-SQL guard

A later addition, after the agent was caught answering a percentage question by
pasting two figures from earlier steps into a third query. Real output, after a
query had already returned 206:

```
>>> run_sql({'query': 'SELECT 206 / 20075.0 * 100 AS pct'})
    ok=False
    ERROR: That query reads from no table, so it only restates numbers already
    written into it and cannot be re-run when the data changes. Write one query
    that derives the figure from the tables: build the parts in a WITH clause or
    sub-queries, then combine them in SQL.
```

The refusal goes back through the same path as a SQL error, so the agent
rewrites the query itself and the user never sees the bad one. Filtering on a
figure is deliberately still allowed -- looking up a row by an id an earlier
query returned is ordinary two-step work, and blocking it would break more than
it protects. This guard has a real hole, described in
[section 8](#8-evaluation-results-and-honest-weaknesses).

### What is not protected

The API key. It is read from `.env` locally and `st.secrets` in the cloud, and
is never written into the repository -- but anyone who can run the app can
spend the key's quota. Demo mode exists for that: it caps questions per
session and disables uploads.

---

## 6. Running it on Windows

The project is pure Python and has no Linux-only parts, so the only difference
is how you create and activate the virtual environment, and how you set the
key.

> **Honesty note.** The commands in this section are the Windows equivalents of
> the commands that were actually run to build and test this project on Linux.
> They have not been executed on a Windows machine, so treat them as the
> documented path rather than as captured output. Everything else in this guide
> is real terminal output.

### Step 1 -- install Python

Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/)
and tick *Add Python to PATH* in the installer. The project pins 3.12 in
`.python-version`, which is also what the deployed app runs.

Check it in PowerShell:

```powershell
python --version
```

### Step 2 -- get the code

```powershell
git clone https://github.com/Bharambevaish/DataPilot.git
cd DataPilot
```

### Step 3 -- create a virtual environment

```powershell
python -m venv venv
venv\Scripts\activate
```

If PowerShell refuses to run the activation script, it is the execution
policy, not the project. Either use the Command Prompt instead, or allow
scripts for your own user once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

You will know it worked because the prompt gains a `(venv)` prefix.

### Step 4 -- install the dependencies

```powershell
pip install -r requirements.txt
```

### Step 5 -- put your API key in a .env file

Get a free key from [console.groq.com/keys](https://console.groq.com/keys).

```powershell
copy .env.example .env
notepad .env
```

Put the key in and save:

```
GROQ_API_KEY=gsk_your_key_here
MODEL_NAME=openai/gpt-oss-120b
```

Do not paste the key anywhere else, and do not commit `.env` -- it is already
in `.gitignore`.

### Step 6 -- generate the sample data and start the app

```powershell
python scripts\make_samples.py
```

```powershell
streamlit run app.py
```

It opens at <http://localhost:8501>.

### Asking from the command line instead

```powershell
python scripts\ask.py "which region had the highest revenue?"
```

### Windows things that catch people out

| Symptom | Cause and fix |
|---|---|
| `python` opens the Microsoft Store | Windows' app alias. Use `py -3.12` instead, or turn the alias off in *Manage app execution aliases*. |
| `venv\Scripts\activate` "cannot be loaded" | PowerShell execution policy -- see step 3. |
| `ModuleNotFoundError: streamlit` | The environment is not active. The prompt should show `(venv)`. |
| Backslash paths fail in a copied command | Linux examples use `/`. On Windows use `scripts\ask.py`, or forward slashes, which Python also accepts. |
| The app starts but every question errors with a key message | `.env` is missing, misnamed (`.env.txt` is the usual culprit -- Notepad adds it), or the key has no quota left. |

---

## 7. How to test that it works

Six levels, cheapest first. Levels 0 to 2 need **no API key at all**, so you
can prove most of the project works before spending a single token. Every
command below was run on 16 December 2026 and the output is copied from the
terminal.

If you are short of time before a demo, run **level 1** and the eight starred
items in level 4.

### Level 0 -- is the environment sane?

```bash
python -c "import duckdb, pandas, sqlglot, streamlit, plotly; print('imports ok')"
```

```
duckdb 2.0.1 | pandas 3.1.2 | sqlglot 30.38.0
streamlit 1.68.0 | plotly 7.2.0
```

Then check the sample data exists. If `data/samples/` is empty, run
`python scripts/make_samples.py` -- the two synthetic files are generated, not
committed as a build artefact of someone's machine.

```
austin_food_inspections.csv          3156 KB
consumer_complaints.csv              4650 KB
covid_daily_reports.csv               613 KB
sales.csv                             347 KB
shop_orders.xlsx                       85 KB
```

**If this fails:** you are almost certainly not in the virtual environment.
`which python` should point inside `venv/`.

### Level 1 -- the automated tests

They need **no API key** and finish in a few seconds. Run them one file at a
time:

```bash
python tests/test_safety.py
python tests/test_agent.py
python tests/test_app.py
python tests/test_schema.py
python tests/test_derivation.py
python tests/test_eval_resume.py
```

On Windows, `python tests\test_safety.py`.

Real output, 17 December 2026:

```
test_agent.py                62 passed, 0 failed
test_app.py                  30 passed, 0 failed
test_charts.py               16 passed, 0 failed
test_derivation.py           45 passed, 0 failed
test_eval_resume.py          46 passed, 0 failed
test_safety.py               30 passed, 0 failed
test_schema.py               27 passed, 0 failed
TOTAL: 256 passed, 0 failed
```

| Suite | Checks | What it proves |
|---|---|---|
| `test_safety.py` | 30 | Safe queries run; dangerous ones are refused, including the `WITH ... INSERT` that starts with an allowed keyword; the row cap and the timeout hold. |
| `test_agent.py` | 62 | The loop, driven by a **scripted fake model** so self-correction, refusal, clarification, the step cap and chart binding are proven every time rather than when the model happens to misbehave. |
| `test_app.py` | 30 | The Streamlit app headless: startup loading, demo-mode banner, uploads disabled, the question cap including its off-by-one, log privacy, missing sample files. |
| `test_schema.py` | 27 | The description the model is shown: types, null counts, value hints, date detection. |
| `test_charts.py` | 16 | The chart picker: a one-row result draws nothing, even when a chart was explicitly asked for, while results with something to compare still get theirs. |
| `test_derivation.py` | 45 | The derive-in-SQL guard, in both directions -- what it must refuse and what it must leave alone. |
| `test_eval_resume.py` | 46 | The measurement harness: questions lost to the API are not scored as wrong, `--resume` re-asks only those, and a score over nothing measured reads as `n/a` rather than `0%`. |

Add `--live` to `test_agent.py` to also ask the real model five questions. That
one needs a key.

**A passing suite is not the same as a working app.** These prove the engine
and the loop. Levels 3 and 4 are what prove the product.

### Level 2 -- prove the safety layers yourself, with no API key

This is the one to run in front of an examiner who asks "how do I know it
cannot delete my data?". Paste it and let them watch.

```bash
python -c "
from src.sql_guard import check_sql, UnsafeSQLError
for sql in ['SELECT region, SUM(quantity) FROM sales GROUP BY region',
            'DROP TABLE sales',
            'WITH x AS (SELECT 1) INSERT INTO sales SELECT * FROM x']:
    try:
        check_sql(sql); print('ALLOWED  ', sql)
    except UnsafeSQLError as e:
        print('REFUSED  ', sql); print('     ->  ', str(e)[:72])
"
```

```
ALLOWED   SELECT region, SUM(quantity) FROM sales GROUP BY region
REFUSED   DROP TABLE sales
     ->   DROP is not allowed. DataPilot is read-only, so only SELECT queries (opt
REFUSED   WITH x AS (SELECT 1) INSERT INTO sales SELECT * FROM x
     ->   INSERT is not allowed. DataPilot is read-only, so only SELECT queries (o
```

The third line is the one worth pointing at: it *starts* with `WITH`, so a
keyword blocklist would wave it through. The parse tree says `INSERT`.

Now the row cap, on real data:

```bash
python -c "
from src.data_loader import load_sample_dataset
from src.executor import Executor
store = load_sample_dataset('sales'); ex = Executor(store)
r = ex.run('SELECT region, COUNT(*) AS orders FROM sales GROUP BY region ORDER BY orders DESC')
print(r.dataframe.to_string(index=False)); print('notes:', r.notes)
print('asked for every row, got:', ex.run('SELECT * FROM sales').row_count)
ex.close(); store.cleanup()
"
```

```
region  orders
 North    1552
  West    1207
 South    1151
  East    1064
notes: ['Added LIMIT 1000 (no limit was given).']
asked for every row, got: 1000
```

4,974 rows exist; 1,000 came back, and the note says so rather than truncating
silently. And the timeout, with a join designed to run away:

```bash
python -c "
import time
from src.data_loader import load_sample_dataset
from src.executor import Executor
store = load_sample_dataset('sales'); ex = Executor(store)
t = time.perf_counter()
try: ex.run('SELECT COUNT(*) FROM sales a, sales b, sales c')
except Exception as e:
    print(f'stopped after {time.perf_counter()-t:.1f}s'); print('->', str(e)[:80])
ex.close(); store.cleanup()
"
```

```
stopped after 10.0s
-> The query took longer than 10 seconds and was stopped. Try narrowing it do
```

(DuckDB prints a progress bar to stderr while it works; that is normal.)

### Level 3 -- the agent from the command line

`scripts/ask.py` runs one question with no Streamlit in the way, which makes it
the fastest way to tell an agent problem from a UI problem. **This needs a
`GROQ_API_KEY`.** Three questions test three different behaviours.

**Does it answer a plain question?**

```bash
python scripts/ask.py "how many orders are there in total?"
```

```
There are 4,974 orders in total.
----------------------------------------------------------------------------
SQL used:
SELECT
  COUNT(*) AS total_orders
FROM sales
LIMIT 1000
----------------------------------------------------------------------------
How it got there:
  1. ok    run_sql: SELECT COUNT(*) AS total_orders FROM sales
----------------------------------------------------------------------------
success=True  refused=False  llm_turns=2  self_corrections=0  time=1.6s
```

**Does it refuse what the data cannot answer?**

```bash
python scripts/ask.py "what is each customer's age?"
```

```
cannot be answered from this data - the table contains no customer identifier
or age information.

success=True  refused=True  llm_turns=1  time=19.4s
```

Note `refused=True`. The failure to watch for here is not a crash -- it is an
agent that *invents* an age column or quietly answers with something else.

**Does it ask instead of guessing?**

```bash
python scripts/ask.py "which is our best product?"
```

```
I need to check what you mean: "best product" could refer to the product with
the highest total revenue, the highest total quantity sold, or the highest
total profit (revenue x discount). Which metric would you like to use?

success=True  refused=False  llm_turns=1  time=26.2s
```

Two readings are right, the third ("profit = revenue x discount") is not a
sensible definition -- which is a fair thing to notice out loud. The behaviour
under test is that it **asked** rather than silently picking one, and it did.

Other flags worth knowing:

```bash
python scripts/ask.py --dataset shop_orders "how many customers never ordered?"
python scripts/ask.py --dataset inspections "how many times has Starbuks been inspected?"
```

The second is the spelling test: the right answer is **206**, and a reply of
186 means it stopped at `ILIKE '%Starbucks%'` and missed the rows spelled
`Starbuck's`. Both answers are possible from the same build -- see the
non-determinism note in section 8.

### Level 4 -- the app in a browser

```bash
streamlit run app.py
```

It opens at `http://localhost:8501`. Work down this list. Each one has broken
at least once, and the eight starred items are the pre-demo minimum.

- [ ] &#9733; **It starts with no local files.** Fresh clone, `make_samples.py` run, app opens on the empty state.
- [ ] &#9733; **Each sample dataset loads** from the sidebar, and the row count in the sidebar matches the file.
- [ ] &#9733; **A simple question answers** -- "how many orders are there?" -- and the SQL panel shows the query.
- [ ] &#9733; **A multi-step question answers** -- "which region's sales dropped the most last quarter?" -- and the steps panel shows more than one tool call.
- [ ] &#9733; **An impossible question is refused**, not answered: "what is each customer's age?" There is no age column, and the reply should say so rather than offer something else.
- [ ] &#9733; **An ambiguous question is asked back**, not guessed: "which is our best product?" should ask whether you mean by revenue or by units.
- [ ] &#9733; **A misspelled name still works**: ask about "Startbucks" or a misspelled city and check the answer is not zero.
- [ ] &#9733; **Upload your own CSV** and ask one question about it.
- [ ] **A chart appears** for a grouped result, and does not appear for a single number.
- [ ] **Demo mode**: banner visible, uploads disabled, and the question cap stops you at the limit rather than at the limit plus one.
- [ ] **No key**: rename `.env`, restart, and check the app explains the problem instead of showing a stack trace.
- [ ] **The log** at `logs/queries.jsonl` has one line per question and contains no row data.

### Level 5 -- the measurement

Checking the published numbers, rather than trusting the write-ups:

```bash
python eval/breakdown.py heldout2-after
```

Prints the by-category table and every failure with its reason, read out of the
saved run rather than typed by hand.

```bash
python eval/rescore.py
```

Re-scores every saved run with today's scorer and reports any question whose
verdict moved. **Run this before reading any before/after comparison**, because
comparing today's run against verdicts saved under an older scorer has already
invented one regression that did not exist in this project.

Running a benchmark yourself costs real tokens -- about 160,000 of a 200,000
daily free allowance for one 30-question set -- so do it deliberately:

```bash
python eval/evaluate.py --questions questions_heldout2.json --label mytest --workers 1 --delay 20
```

If the allowance runs out partway, the questions it never asked are recorded as
**not measured** rather than wrong, and this finishes the run later:

```bash
python eval/evaluate.py --questions questions_heldout2.json --label mytest --resume
```

### When something is wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| `ModuleNotFoundError` on a first-party import | Running from the wrong directory | Run from the repository root, not from `src/` |
| Imports fail for `duckdb`, `streamlit`, ... | Virtual environment not active | `source venv/bin/activate`, or `venv\Scripts\activate` on Windows |
| "The Groq API key was rejected" | Key missing, stale or misspelled | Check `GROQ_API_KEY` in `.env`; `.env.example` has the variable names |
| "Groq's free-tier limit for today is used up" | 200,000 tokens spent today | It resets tomorrow. Levels 0-2 still work with no key at all |
| "Groq's per-minute rate limit was hit" | Too many questions too fast | Wait a minute. For benchmarks use `--workers 1 --delay 20` |
| An answer of 0 or an empty table | A value is spelled differently in the data | This is the `find_values` case -- ask "what values look like X?" |
| A number that looks far too large | A cumulative column summed across dates | Check whether the schema marks that column as a running total |
| The app loads but the sidebar shows no datasets | Samples not generated | `python scripts/make_samples.py` |
| A chart does not appear | The result is a single number | Working as intended -- charts need something to compare |

---

## 8. Evaluation results, and honest weaknesses

### The four question sets

| Set | Dataset | 30 questions each | Status |
|---|---|---|---|
| easy | made-up `sales`, `shop_orders` | straightforward and grouped questions | regression check |
| hard | COVID daily reports + sales | messy values, typos, multi-step, ambiguous, impossible | tuning set |
| held-out 1 | CFPB consumer complaints | same five categories | **used for tuning from now on** |
| held-out 2 | Austin food inspections | same five categories | **the unseen result** |

The two held-out sets were written **before** the fixes they were used to
judge, and never looked at while making them. That is the only thing that makes
their numbers mean anything. Once a set's failures have been read and
diagnosed, it stops being unseen -- which is why the CFPB set is now labelled a
tuning set, and why a future unseen claim needs a fifth set.

### The numbers

| Benchmark | Before the last round of fixes | After |
|---|---|---|
| Easy set -- regression check | 100% (30/30) | 100% (30/30) |
| Hard set, COVID + sales *(tuning set)* | 66.7% (20/30) | 83.3% (25/30) |
| Held-out CFPB *(tuning set from now on)* | 83.3% (25/30) | 90.0% (27/30) |
| **Held-out Austin *(unseen)*** | no before -- written after the fixes | **76.7% (23/30)** |

The Austin set, by category:

| Category | Correct | Measured | Accuracy |
|---|---|---|---|
| messy_values | 4 | 7 | 57.1% |
| typo | 2 | 4 | 50.0% |
| multi_step | 5 | 7 | 71.4% |
| ambiguous | 6 | 6 | **100.0%** |
| impossible | 6 | 6 | **100.0%** |
| **Overall** | **23** | **30** | **76.7%** |

### What the agent is good at

**Judgement.** On the unseen set it refused all six questions the data cannot
answer, and asked a clarifying question on all six ambiguous ones -- guessing at
none of them and over-refusing none of them. The hardest of those was a request
for a five-star hygiene rating when the data holds a 0-100 score and a
published `90+ (Green)` band -- two tempting substitutes. Real answer:

```
cannot be answered from this data - the dataset provides inspection scores
(0-100) and score categories, but it does not contain a hygiene rating
expressed on a five-star scale.
```

That is the behaviour wanted: refuse first, name what does exist as a
*different* thing, attach no number to it.

### What it is still bad at -- be honest about these

**1. It stops at the first pattern that returns rows.** Four of the seven
failures are this. Asked how many times Starbucks has been inspected, it wrote
`ILIKE '%Starbucks%'` and answered 186. The right answer is 206, because 20 rows
are spelled `Starbuck's`. Nothing looked wrong: the query ran and returned a
number. An empty result triggers a retry; a *partial* result does not.

**2. The same question can get two different answers.** The benchmark run of 12
December answered that Starbucks question correctly with 206. Running the same
question again on 13 December, same agent, same temperature 0, gave 186. The
provider is not deterministic, so a single run carries roughly two questions of
noise either way, and "76.7%" is better read as "mid-to-high seventies".

**3. It does not notice that one column holds two formats.** Three of the seven
failures are ZIP codes. The Austin data stores 16,933 rows as ZIP+4
(`78701-2913`) and 3,134 as a bare ZIP5 (8 are empty), in the same column. Grouping on the raw
column splits one real ZIP across up to 255 forms, so "which ZIP has the most
inspections?" came back as 78759 with 341 instead of 78660 with 1,472. The
schema description it is shown reports 3,475 distinct values and three
examples, all in ZIP+4 form -- nothing tells it two formats are mixed, so it
would have to notice for itself.

**4. `find_values` compares whole values, not substrings.** Asked what resembles
"Starbuks" it returns `Starbucks` and `Starbuck's`, 4 rows each -- not the 67
chain spellings like `PF - Starbucks Coffee #14099`. It is the right tool for
"is this name spelled differently?" and the wrong tool for "find every branch of
this chain", and the prompt does not currently draw that line.

**5. The derive-in-SQL guard has a hole.** It only inspects numbers with four or
more significant digits, to avoid refusing round thresholds and years. A copied
figure like `206` slips through, and adding a `FROM` clause defeats it entirely:

```
>>> run_sql({'query': 'SELECT 206 / 20075.0 * 100 AS pct FROM austin_food_inspections'})
    ok=True
    The query returned 1,000 row(s). Added LIMIT 1000 (no limit was given).

    pct
    ---
    1.0261519302615194
    1.0261519302615194
    ... (998 more identical rows)
```

That query is allowed, is not reproducible, and returns the same number 1,000
times. The guard catches the common shape, not every shape.

**6. Free-tier limits shape what can be measured.** Groq's free tier allows
200,000 tokens a day, and one 30-question run costs about 160,000 of them. The
cap is invisible until a real request hits it -- a small probe request is
accepted while a full-sized agent request is refused, because the limit is
checked against *used plus requested*. One regression run was cut off at
question 15 for this reason; `--resume` re-asks only the lost questions, and
questions lost to the API are reported separately and never counted as wrong.

### Four harness bugs, written down on purpose

Every one of these made a reported number wrong, and none was the agent's
fault. They are listed here because the failure mode is the dangerous one: a
benchmark that blames the agent for the harness reports a number that is wrong
and believable at the same time.

1. **API refusals counted as wrong answers.** Two baselines read 66.7% when
   nine of thirty questions had never been asked.
2. **A comparison against stale verdicts.** Today's run was compared with
   verdicts saved under an older scorer, which invented a regression that did
   not exist. `rescore.py` exists because of this.
3. **A gold query that could not run, scored as an agent failure.** One gold
   SQL used syntax DuckDB accepts but this project's own guard rejects, so the
   comparison had nothing to compare against -- while the agent had answered
   correctly. That one question is the difference between 73.3% and 76.7%.
4. **A score over nothing printed as 0%.** A run that lost all three
   unanswerable questions still reported `refusals correct 0.0%`, which reads as
   failing every refusal when none was asked. Both now report `n/a`.

---

## 9. Explaining it in 30 seconds

> DataPilot answers plain-English questions about a spreadsheet by writing and
> running SQL. The point is that it is an **agent**, not a chatbot: the model
> never sees the data, it sees a description of the tables and five tools, and
> it has to ask. Every number in an answer comes from a query the user can see
> and re-run. SQL is parsed with sqlglot and only queries are allowed, the
> DuckDB connection is opened read-only with no file access, and there is a
> row cap and a timeout. When a query fails, the error is the tool's reply, so
> the model fixes its own SQL on the next turn -- I did not write recovery code
> for that. I measure it on four 30-question sets, two of them written before
> the fixes they judge and never looked at while making them; on the last
> unseen set it scores 76.7%, refuses everything the data cannot answer, and
> asks instead of guessing when a question is ambiguous. Its remaining
> weakness is messy text: it settles for the first filter that returns rows
> rather than the one that is actually right.

### If they ask one follow-up

| Question | Short answer |
|---|---|
| "How do you stop it deleting my data?" | Three layers: sqlglot parse allows only queries, the connection is physically read-only, and nothing runs longer than 10 seconds or returns more than 1,000 rows. The `WITH ... INSERT` case is the one that shows why parsing beats keyword matching. |
| "How do you know it is right?" | Two scores per question: did the result table match the gold query, and did the sentence state the right figure. The second matters because a correct table with a wrong sentence is still a wrong answer to the user. |
| "Why not just fine-tune a model?" | Nothing here needs new model weights. The accuracy came from the schema description, fourteen prompt rules, and making failures readable. It is also auditable: you can read the rules. |
| "What was the hardest bug?" | Not in the agent -- in the measurement. Three times a reported number was wrong because the harness blamed the agent for its own faults. That is why `rescore.py` exists and why questions lost to the API are reported separately. |
| "What would you do next?" | Teach it that a partial match is as suspicious as an empty one, and let the schema description flag a column that holds more than one format. Those two account for all seven remaining failures on the unseen set. |
