# DataPilot -- ask your data questions in plain English

Upload a spreadsheet, ask a question the way you would ask a colleague, and get
an answer **with the SQL that produced it**, the result table and a chart.

> *"Which region's sales dropped the most last quarter?"*
>
> **South's revenue fell the most, from 8.32 million in Q3 to 5.12 million in
> Q4 2024 -- a drop of 38.5%.**
>
> ...shown alongside the exact SQL, the four-row result table, and a chart.

DataPilot is an **AI agent**, not a chatbot. It is given tools, and it decides
how to use them: it inspects the table structure, writes SQL, runs it against a
read-only database, reads the error and rewrites the query when it gets one, and
only then answers. Every number it reports comes from a query you can see.

![Answering a question](docs/screenshots/03-answer.png)

---

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [The full project guide](docs/PROJECT_GUIDE.md) -- every file, one question
  traced end to end, the Windows setup, the testing checklist and the honest
  weaknesses
- [How it works](#how-it-works)
- [Safety: three layers of defence](#safety-three-layers-of-defence)
- [Evaluation results](#evaluation-results)
- [Project layout](#project-layout)
- [Limitations](#limitations)
- [Future work](#future-work)

---

## What it does

| | |
|---|---|
| **Ask in English** | "Who are the top 3 customers by total spend?" |
| **Works on your files** | CSV, TSV or Excel. Each Excel sheet becomes a table, so questions can join across sheets. |
| **Shows its working** | Every answer carries the SQL, the result table, and a step-by-step list of what the agent did. |
| **Fixes its own mistakes** | A failed query comes back as a readable error, which the agent reads and corrects. |
| **Refuses honestly** | If the data cannot answer the question, it says so instead of inventing a number. |
| **Cannot damage your data** | Read-only by three independent mechanisms. |
| **Charts when useful** | Chart type chosen from the shape of the result, not guessed. |

### Seeing how it got there

Every answer can be unfolded: the SQL it ran, and each step it took, including
any query that failed and the error it learned from.

![SQL and agent steps](docs/screenshots/04-sql-and-steps.png)

### Charts chosen from the result

![Monthly revenue by region](docs/screenshots/06-chart.png)

### Your own files

Messy headers are fine -- `Monthly Salary (INR)` becomes `monthly_salary_inr`
before the agent ever sees it.

![Uploaded file](docs/screenshots/07-uploaded-file.png)

---

## Quick start

Python 3.10 or newer. Tested on 3.12 and 3.13; `.python-version` pins 3.12,
which is also what the deployed app uses.

```bash
git clone https://github.com/Bharambevaish/DataPilot.git
cd DataPilot
```

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Get a free API key from [console.groq.com/keys](https://console.groq.com/keys),
then:

```bash
cp .env.example .env
```

Open `.env` and put your key in it:

```
GROQ_API_KEY=gsk_your_key_here
MODEL_NAME=openai/gpt-oss-120b
```

Generate the two sample datasets, then start the app:

```bash
python scripts/make_samples.py
```

```bash
streamlit run app.py
```

It opens at <http://localhost:8501>. Pick a sample dataset in the sidebar, or
upload your own file, and ask a question.

### Without the web app

```bash
python scripts/ask.py "which region had the highest revenue?"
```

```bash
python scripts/ask.py --dataset shop_orders "how many customers never ordered?"
```

### Running the tests

```bash
python tests/test_safety.py
```

```bash
python tests/test_agent.py
```

```bash
python tests/test_app.py
```

```bash
python tests/test_schema.py
```

```bash
python tests/test_derivation.py
```

```bash
python tests/test_eval_resume.py
```

All six need **no API key** and run in a few seconds (229 checks, and they pass
on both Python 3.12 and 3.13):

| Suite | Checks | What it covers |
|---|---|---|
| `test_safety.py` | 30 | 6 kinds of safe query run; 18 kinds of dangerous query refused; row caps and the timeout enforced |
| `test_agent.py` | 62 | the agent loop, driven by a *scripted* fake model so self-correction, refusal, clarification, the step cap and chart binding are proven deterministically |
| `test_app.py` | 30 | the Streamlit UI headless: startup data loading, demo-mode banner, uploads disabled, the question cap (including off-by-one), log privacy, missing sample files |
| `test_schema.py` | 27 | the description the model is shown: types, null counts, value hints, date detection |
| `test_derivation.py` | 45 | the derive-in-SQL guard, in both directions -- what it must refuse and what it must leave alone |
| `test_eval_resume.py` | 35 | the evaluation harness: API losses are not scored as wrong, `--resume` re-asks only those, and a score over nothing measured reads as `n/a` |

Add `--live` to `test_agent.py` to also ask the real model five questions,
including one needing a JOIN and one the data cannot answer.

### Deploying to Streamlit Community Cloud

The repository is ready to deploy as-is: the sample data is committed, so the
app opens with a dataset loaded and nothing has to be generated first.

1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
2. **Create app** -> **Deploy a public app from GitHub**.
3. Repository `Bharambevaish/DataPilot`, branch `main`, main file `app.py`.
4. Open **Advanced settings** and set **Python version to 3.12**. This is the
   only place the Python version can be set, and it cannot be changed later
   without deleting and redeploying the app.
5. Still in **Advanced settings**, paste into the **Secrets** box:

```toml
GROQ_API_KEY = "gsk_your_key_here"
MODEL_NAME = "openai/gpt-oss-120b"
DEMO_MODE = "true"
MAX_QUESTIONS_PER_SESSION = "20"
```

6. **Deploy**.

`DEMO_MODE = "true"` turns off file uploads, serves only the bundled sample
data, caps questions per visit, withholds other visitors' questions from the
logs tab, and shows a banner asking people not to upload private data.

**On the shared free tier**, Groq limits tokens per minute. When that limit is
reached the app says so and suggests waiting a minute, rather than showing an
error; if a query had already run, its SQL and result table are still shown.

---

## How it works

```mermaid
flowchart TD
    FILE[("Your CSV or Excel file")]
    FILE --> LOAD["data_loader<br/>clean the column names<br/>detect dates, load into DuckDB"]
    LOAD --> SCH["schema description<br/>tables, columns, types,<br/>value hints, sample rows"]

    Q["Question in plain English"] --> AG
    SCH --> AG

    subgraph LOOP ["The agent loop"]
        AG["LLM via Groq<br/>tool calling<br/>(at most 6 steps)"]
        T["Tools<br/>list_tables, describe_table<br/>run_sql, make_chart"]
        AG -->|"calls a tool"| T
        T -->|"result, or an error to learn from"| AG
    end

    T -->|"SQL"| G["sql_guard<br/>parse with sqlglot<br/>allow only SELECT<br/>add a row limit"]
    G -->|"refused, with a readable reason"| T
    G -->|"allowed"| X["executor<br/>read-only DuckDB<br/>no file access, 10s timeout"]
    X -->|"rows, or a database error"| T

    AG --> OUT["Answer in words<br/>plus the SQL used,<br/>the result table and a chart"]
```

The loop is the whole idea. The model is never handed the data; it is handed a
list of tools and has to ask. Each tool returns **text** -- including failures,
which come back as `ERROR: Referenced column "revenue" not found`. That is what
lets the agent repair its own query on the next turn, without any recovery code
being written for it.

Three prompt rules do most of the work for accuracy:

1. Use only the listed tables and columns, spelled exactly as given.
2. Every number in the answer must come from a query result in this
   conversation -- no estimating, no remembering.
3. Read "last quarter" against the newest date **in the data**, not today's
   real date.

Rule 2 is also enforced in code: if the model produces an answer without ever
running a query, the answer is thrown away and the user is told, rather than
shown a number that came from nowhere.

---

## Safety: three layers of defence

The agent writes SQL, and an LLM writing SQL against your data is exactly the
situation where "it'll probably be fine" is not good enough. There are three
independent mechanisms, and any one of them would block most attacks.

### Layer 1 -- parse the SQL and allowlist it (`src/sql_guard.py`)

The query is parsed with `sqlglot` into a syntax tree, and the whole statement
must be a query (`SELECT`, `WITH ... SELECT`, or a `UNION` of those).

This is an **allowlist, not a blocklist**. Scanning the text for the word
`DROP` is easy to defeat and can never cover a statement type you did not
think of. Requiring the parsed statement to *be* a SELECT refuses everything
else automatically -- `INSERT`, `UPDATE`, `DELETE`, `DROP`, `CREATE`, `ALTER`,
`ATTACH`, `COPY`, `PRAGMA`, `SET`, `INSTALL` and anything added to DuckDB in
future.

It also rejects multiple statements (so `SELECT 1; DROP TABLE x` fails), blocks
file- and network-reading functions by name and by prefix (`read_*`, `write_*`,
`glob`, ...), verifies every table named exists, and adds a row limit.

### Layer 2 -- the connection physically cannot write (`src/executor.py`)

DuckDB is opened with:

```python
duckdb.connect(path, read_only=True, config={"enable_external_access": False})
```

`read_only=True` makes the engine refuse every statement that changes data.
`enable_external_access=False` makes it refuse all filesystem and network
access, which blocks `COPY ... TO '/tmp/leak.csv'`,
`read_csv_auto('/etc/passwd')`, `ATTACH` and `INSTALL`.

This layer was tested **with the parser bypassed**, and refuses all of them on
its own. So a bug in layer 1 is not enough to lose data.

### Layer 3 -- nothing can run away

Every query gets a row limit (default 1,000, and an over-large `LIMIT` is
lowered rather than honoured) and a wall-clock timeout (default 10 seconds)
enforced with DuckDB's `interrupt()`.

### Verified, not assumed

`tests/test_safety.py` runs 30 checks: 6 kinds of safe query work, **18 kinds
of dangerous query are refused with a readable reason**, and the limits and
timeout are shown working on real data.

```
  PASS  two statements at once (SQL injection style): refused -> Only one statement is allowed...
  PASS  read a file from the machine: refused -> The function read_csv_auto() is not allowed...
  PASS  write results out to a file: refused -> COPY is not allowed. DataPilot is read-only...
  PASS  a runaway query is stopped after ~2.0s
```

---

## Evaluation results

"It worked when I tried it" is not evidence, so there is a benchmark:
**30 questions with hand-written gold SQL** (`eval/questions.json`) -- 10 easy,
10 medium, 7 hard (JOINs, percentage change, multi-step) and 3 that the data
**cannot** answer.

```bash
python eval/evaluate.py --label myrun
```

### Why results are compared, not SQL text

Comparing generated SQL to reference SQL as strings is a bad measure, because
many different queries produce the same correct answer. So both queries are
**run**, and the results compared, ignoring row order, column names and
floating-point noise. That is *execution accuracy*, the standard measure in the
text-to-SQL literature.

Two scores are reported, because they answer different questions:

- **Execution accuracy** -- the agent's result table matches the gold table.
- **Answer accuracy** -- the agent's *sentence* states the gold figure.

The gap is real: asked "which region fell the most", the agent often returns
all four regions and says "South" in the sentence. Strict execution accuracy
calls that a miss; the person reading the app got the right answer. Reporting
only the flattering number would be dishonest.

### Before and after

| | v1 baseline | v2 improved |
|---|---|---|
| **Overall accuracy** | **96.7%** (29/30) | **100%** (30/30) |
| Easy (10) | 100% | 100% |
| Medium (10) | 100% | 100% |
| Hard (7) | 85.7% | **100%** |
| Unanswerable refused (3) | 100% | 100% |
| Execution accuracy (strict) | 96.3% | 92.6% |
| Answer accuracy | 88.9% | **100%** |
| Average time per question | 22.4s | 24.1s |

The full write-up, including what each failure was and what was changed, is in
**[eval/results.md](eval/results.md)**.

### A harder set, on real data

100% means the benchmark stopped being useful, so there is a second, nastier
set of 30 questions (`eval/questions_hard.json`) run mostly against the real
JHU COVID data described above — misspelled questions, under-specified
questions, multi-step comparisons, and questions the data cannot answer.

```bash
python eval/evaluate.py --questions questions_hard.json --label hard --workers 1 --delay 20
```

| Category | Easy set | Hard set |
|---|---|---|
| **Overall** | 100% (30/30) | **66.7% (20/30)** |
| Misspelled questions | – | 100% (4/4) |
| Refuse when a column is missing | 100% (3/3) | 100% (6/6) |
| Multi-step comparisons | 100% | 85.7% (6/7) |
| Messy real values | – | 57.1% (4/7) |
| **Ambiguous questions** | – | **0% (0/6)** |

The headline finding is the contrast in the last two rows. When a column is
**missing**, the agent refuses cleanly every single time. When the question is
**unclear**, it never once asks what was meant — it picks a reading and
answers confidently. Asked "how many cases were there in total?" it summed a
cumulative column across 60 days and reported 4,855,987 with no caveat.

That is a design gap, not a weak model: the prompt has a rule for "the data
cannot answer this" and no rule for "I do not know what you are asking".
Written up in full, with every failure and two weaknesses it exposed in the
scorer itself, in **[eval/results_hard.md](eval/results_hard.md)**. The agent
has deliberately **not** been changed to fix any of it — that is the next
experiment.

The headline finding is worth repeating: the single v1 failure turned out to be
**a bug in the measurement, not in the agent**. The model wrote "Cotton T‑Shirt"
with a Unicode non-breaking hyphen; the gold answer used an ASCII one, so a
correct answer was scored wrong. When a metric says your system failed, check
the metric too.

![Query logs](docs/screenshots/05-query-logs.png)

---

## Project layout

```
DataPilot/
├── app.py                   Streamlit UI (interface only - no SQL, no prompts)
├── .python-version          pins Python 3.12 for local tooling and deploys
├── src/
│   ├── config.py            settings: st.secrets -> env vars -> .env
│   ├── data_loader.py       CSV/XLSX -> DuckDB tables, clean column names, detect dates
│   ├── schema.py            the text description of the data that the LLM reads
│   ├── sql_guard.py         safety layer 1: parse the SQL, allow only SELECT
│   ├── executor.py          safety layers 2 and 3: read-only DuckDB, limits, timeout
│   ├── tools.py             the four tools the agent may call, with JSON schemas
│   ├── agent.py             the agent loop and the system prompt
│   ├── charts.py            picks a chart type from the shape of the result
│   └── logger.py            one JSON line per question, for the logs tab
├── scripts/
│   ├── make_samples.py      generates the two sample datasets (fixed seed)
│   ├── fetch_covid_sample.py rebuilds the real dataset from its published source
│   └── ask.py               ask a question from the command line
├── eval/
│   ├── questions.json       30 questions with gold SQL (the easier set)
│   ├── questions_hard.json  30 harder questions: messy values, typos,
│   │                        ambiguity, and questions that should be refused
│   ├── evaluate.py          execution accuracy + answer accuracy
│   ├── results.md           the full evaluation write-up
│   └── results_hard.md      the harder set: the honest, unflattering numbers
├── tests/
│   ├── test_safety.py       30 checks on the safety layers
│   ├── test_agent.py        31 checks on the agent loop, using a scripted fake model
│   └── test_app.py          30 checks on the UI, headless, no API key needed
└── docs/
    └── interview-notes.md   my own notes on every design decision
```

### The sample data

`python scripts/make_samples.py` generates both datasets from a fixed random
seed, so they are identical on every machine -- which is what lets the
evaluation store expected answers.

- **`sales.csv`** -- 4,974 order lines for 2024: region, city, product,
  category, quantity, unit price, discount. Weekends are busier, November and
  December peak, and the South region deliberately loses about 38% of its
  revenue in Q4, so the demo question has a real, checkable answer.
- **`shop_orders.xlsx`** -- a `customers` sheet and an `orders` sheet, so most
  questions need a JOIN. 32 customers have never ordered, which makes
  `LEFT JOIN` questions meaningful.

### The real dataset

The two samples above are synthetic, which makes them tidy in ways real data
never is. So the repository also ships one genuinely messy **real** dataset:

- **`covid_daily_reports.csv`** -- 9,797 rows of published data from the
  [Johns Hopkins CSSE COVID-19 repository](https://github.com/CSSEGISandData/COVID-19),
  the daily reports from 2020-01-22 to 2020-03-21, combined from the 60 daily
  files. **Nothing was cleaned and nothing was dirtied** -- every value is
  exactly as published. `python scripts/fetch_covid_sample.py` rebuilds it
  from source so the provenance is checkable.

  What is wrong with it, all of it real:

  | Problem | Scale |
  |---|---|
  | Missing values | no province on 37.8% of rows, no coordinates on 43.9%, no death count on 4.4% |
  | The same country under different names | `China`/`Mainland China`, `South Korea`/`Republic of Korea`/`Korea, South`, `Iran`/`Iran (Islamic Republic of)`, and more -- 218 distinct country values for far fewer countries |
  | Mixed date formats | six formats in one column, e.g. `2020-03-01T10:13:19` beside `3/11/20 20:00` |
  | A semantic trap | the counts are **cumulative per day**, so `SUM(confirmed)` across dates inflates the answer roughly 60-fold |

  This is what `eval/questions_hard.json` is built on. See
  [eval/results_hard.md](eval/results_hard.md) for how the agent copes --
  considerably less well than on the synthetic data.

---

## Limitations

Worth being straight about these.

- **Accuracy depends on the model.** 100% is on *these* 30 questions against
  *this* synthetic data with `openai/gpt-oss-120b`. It is enough to catch
  regressions, not a general accuracy claim.
- **Real data is messier.** Inconsistent category spellings, nulls everywhere
  and five date formats in one column are harder than anything here.
- **No follow-up questions.** Each question starts a fresh conversation, so
  "and what about the North?" will not work. That is a deliberate trade-off:
  no cross-question contamination, but no memory either.
- **Files are read into memory**, hence the 10 MB upload cap.
- **Value hints do not scale.** Listing every distinct value works for 12
  cities, not for 50,000 customer names.
- **Each question costs an API call or several** -- about 2 model turns on
  average, and 20-25 seconds.

## Future work

1. Follow-up questions, by keeping the last result in context.
2. Few-shot examples in the prompt -- the most common text-to-SQL accuracy win.
3. Show confidence: flag answers that needed several self-corrections.
4. A bigger, deliberately ambiguous evaluation set, where asking a clarifying
   question is the right behaviour.
5. Connect to a read-only PostgreSQL user instead of only files.
6. A `POST /ask` FastAPI endpoint so other apps can use the agent.

---

## Built with

Python · [DuckDB](https://duckdb.org) · [sqlglot](https://github.com/tobymao/sqlglot) ·
[Groq](https://groq.com) tool calling · [Streamlit](https://streamlit.io) ·
[Plotly](https://plotly.com/python/) · pandas
