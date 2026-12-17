# DataPilot — Interview Prep

<div class="byline"><span class="chip">17 December 2026</span> &nbsp;·&nbsp; <span class="chip">@vaishnavi bharambe</span></div>

## What this project proves to an employer

Most student projects are a model in a notebook. This one is a **working product
with an agent inside it, safety layers around it, and an honest measurement of
how well it does.** That combination is rare, and it is what you should lead
with.

| What companies hire for | What DataPilot shows | The line to say |
|---|---|---|
| **AI / LLM engineering** | A real tool-calling agent loop, not a prompt in a text box. 5 tools, 14 prompt rules, a 6-step cap, self-correction | "I built the agent loop myself — the model asks for a tool, my code decides whether to run it." |
| **Backend and data** | DuckDB over CSV/Excel, schema introspection, SQL generation, read-only execution, row caps and timeouts | "Every query is parsed before it runs, and the connection physically cannot write." |
| **Security thinking** | A parse-tree allowlist instead of a keyword blocklist, three layers of defence, secrets kept out of Git | "A blocklist would pass `WITH x AS (SELECT 1) INSERT …`. A parser catches it." |
| **Testing** | 256 automated checks, seven suites, a scripted fake model so an LLM app can be tested deterministically | "I test the loop without calling the model, so the tests pass or fail for real reasons." |
| **Measurement and honesty** | Four 30-question benchmarks, two of them held out, with the weaknesses written down | "My unseen number is 76.7%. The 100% is on data I tuned against, so I don't quote it." |
| **Product sense** | The user sees the SQL, the table and a chart; it refuses what it can't answer and asks when a question is unclear | "If it can't answer, it says so instead of inventing a column." |

**Tailoring this.** If the company does AI products, lead with the agent loop
and the evaluation. If it does web or data engineering, lead with the safety
layers and the testing. If it is a consultancy, lead with the fact that you
shipped a complete product and measured it.

---

## The project in one minute (say this out loud)

> "DataPilot is an *Ask Your Data* web app. You upload a CSV or Excel file, or
> pick a sample dataset, and ask a question in plain English — 'which region's
> sales dropped the most last quarter?' It replies in a sentence, and shows you
> the **SQL it ran**, the table that came back, and a chart when one helps.
>
> The important word is **agent**. The model never sees my data. It is given a
> description of the tables and five tools, and it has to ask: `list_tables`,
> `describe_table`, `find_values`, `run_sql`, `make_chart`. So every number in
> an answer came from a query the user can see and re-run.
>
> Safety has three layers: the SQL is parsed with **sqlglot** and only queries
> are allowed, the **DuckDB** connection is opened read-only with no file
> access, and nothing runs longer than 10 seconds or returns more than 1,000
> rows.
>
> When a query fails, the error text is what the tool returns, so the model
> reads it and fixes its own SQL on the next turn — I did not write retry code
> for that; it falls out of the design.
>
> It is Python, DuckDB, sqlglot, Streamlit and Plotly, with the model served by
> **Groq**. I measure it on four 30-question benchmarks with hand-written gold
> SQL. On the **unseen** set it scores **76.7%**, refuses every question the
> data cannot answer, and asks a clarifying question instead of guessing when
> the question is ambiguous."

**Three things to stress:** you built it end to end (file → schema → agent →
guard → database → answer); you made it **safe and auditable**; and you
**measured it honestly**, including what it still gets wrong.

---

## How it works

<div class="diagram">
<div class="dgroup">
<div class="dgroup-title">Getting the data ready &mdash; no model involved</div>
<div class="drow">
<div class="dbox"><b>Your file</b><span>CSV or Excel, up to 10&nbsp;MB, or a bundled sample dataset</span></div>
<div class="darrow">&#8594;</div>
<div class="dbox"><b>data_loader</b><span>tidy column names to snake_case, detect date columns, load every sheet into DuckDB</span></div>
<div class="darrow">&#8594;</div>
<div class="dbox"><b>schema description</b><span>columns, types, missing counts, example values, first 3 rows &mdash; the model’s only view of the data</span></div>
</div>
</div>
<div class="dgroup dgroup-hi">
<div class="dgroup-title">The agent loop &mdash; at most 6 steps</div>
<div class="drow">
<div class="dbox dbox-hi"><b>LLM via Groq</b><span>openai/gpt-oss-120b, temperature 0, tool calling</span></div>
<div class="darrow">&#8646;</div>
<div class="dbox"><b>5 tools</b><span>list_tables, describe_table, find_values, run_sql, make_chart &mdash; every one returns text, including its errors</span></div>
</div>
<div class="dnote">A failed query comes back as text, so the model reads the error and rewrites the SQL itself.</div>
</div>
<div class="dgroup">
<div class="dgroup-title">Running the SQL &mdash; three layers of defence</div>
<div class="drow">
<div class="dbox"><b>sql_guard</b><span>parse with sqlglot, allow only one SELECT, block file-reading functions, add a row limit</span></div>
<div class="darrow">&#8594;</div>
<div class="dbox"><b>executor</b><span>read-only DuckDB, no external access, 1,000-row cap, 10-second timeout</span></div>
<div class="darrow">&#8594;</div>
<div class="dbox"><b>answer</b><span>a sentence, the SQL that ran, the result table and a chart when it helps</span></div>
</div>
</div>
</div>

<div class="caption">DataPilot architecture · the model can ask for anything; my code decides what actually runs.</div>

The highlighted box is the only "AI" part. Everything around it is ordinary
engineering — and that is a good point to make in an interview, because it is
the engineering that makes the AI safe to use.

---

## Tech stack

| Layer | Technology | Why it was chosen |
|---|---|---|
| Language | Python 3.12 | One language for the data work and the app; pinned in `.python-version` |
| Web app | Streamlit 1.68 | A Python script becomes a web app with no JavaScript, and deploys free |
| Database | DuckDB 2.0 | Runs SQL directly over CSV and Excel, no server to install; columnar, so aggregations are fast; **can be opened read-only with external access disabled** |
| Model | `openai/gpt-oss-120b` via Groq, temperature 0 | Free tier, very fast, supports tool calling — which the whole design depends on |
| SQL safety | sqlglot 30 | Parses SQL into a tree, so the check is on *what the statement is*, not on which words it contains |
| Data reading | pandas 3.1 + openpyxl | Reads CSV and multi-sheet Excel, detects dates |
| Charts | Plotly 7.2 | Interactive charts inside Streamlit, chosen from the shape of the result |
| Config | python-dotenv + `st.secrets` | `.env` locally, Streamlit secrets in the cloud — no key ever in the code |
| Testing | 256 checks in seven plain-Python suites | No API key needed, so tests run anywhere in seconds |
| Version control | Git + GitHub, 27 commits | A readable history of how it was built |

---

## Key features

- **A real agent loop.** The model calls a tool, my code runs it, the result
  goes back as text, repeat — up to 6 steps. Not a single prompt-and-reply.
- **The model never sees your data.** It gets a schema description and has to
  query for everything else.
- **Self-correction, for free.** A SQL error is the tool's reply, so the model
  reads `Referenced column "restaurant_nme" not found` and fixes it next turn.
- **Three safety layers.** sqlglot parse-tree allowlist → read-only DuckDB with
  `enable_external_access=False` → 1,000-row cap and a 10-second timeout
  enforced by a watchdog thread calling DuckDB's `interrupt()`.
- **It refuses rather than inventing.** No age column means "cannot be answered
  from this data", not a made-up number and not a different metric dressed up
  as the one you asked for.
- **It asks when a question is unclear.** "Which is our best product?" gets
  "by revenue or by units?" instead of a confident guess.
- **It handles misspellings.** `find_values` answers "what in this column looks
  like *Starbuks*?" — and matches word by word, because "South Korea" and
  "Korea, South" share almost no character sequence while "Iran" and "Iraq"
  are 75% identical.
- **Derive-in-SQL rule.** The agent may not paste a figure from an earlier step
  into a calculation; it must write one query that derives it, so the SQL on
  screen can always be re-run.
- **Charts chosen by shape.** Time on the x-axis → line; categories → bar, one
  colour; many categories → horizontal bars so the labels fit.
- **Demo mode.** Caps questions per session and disables upload, because the
  deployed app shares one API key.
- **A measurement harness.** Four question sets, two scorers, `--resume` for
  when the daily token allowance runs out, and `rescore.py` so a before/after
  comparison is never made across two different scorers.

---

## Results (quote these honestly)

| Benchmark | Data | Before fixes | After |
|---|---|---|---|
| Easy set — regression floor | synthetic sales | 100% (30/30) | **100% (30/30)** |
| Hard set — *tuning set* | real JHU COVID | 66.7% (20/30) | **83.3% (25/30)** |
| Held-out CFPB — *tuning set now* | real complaints | 83.3% (25/30) | **90.0% (27/30)** |
| **Held-out Austin — the unseen one** | real inspections | written after the fixes | **76.7% (23/30)** |

The unseen set, by category:

| Category | Score | What it means |
|---|---|---|
| ambiguous | **6/6** | Asked back every time instead of guessing |
| impossible | **6/6** | Refused every question the data cannot answer |
| multi_step | 5/7 | Two-part questions |
| messy_values | 4/7 | Spelling variants and mixed formats — the weak spot |
| typo | 2/4 | Misspelled questions |

**The number to quote is 76.7%**, because it is the only one measured on data
the agent had never seen, with questions written *after* the fixes were frozen.
120 questions were attempted in the before/after round and 120 were measured —
nothing is counted as wrong because of an API failure.

**The result worth telling as a story:** the ambiguous row used to be **0/6**.
Asked "how many cases were there in total?", the agent summed a *cumulative*
COVID column across 60 days and reported **4,855,987** with no caveat — an
answer inflated about sixtyfold that looks perfectly reasonable. The prompt had
a rule for "the data cannot answer this" and no rule for "I don't know what
you're asking". Adding one took that category to 6/6 on data it had never seen.

---

## Honest limitations

Say these before you are asked. Every one is measured, not guessed.

- **It settles for the first filter that returns rows.** `ILIKE '%Starbucks%'`
  returns 186 rows and looks fine; the right answer is 206, because 20 rows are
  spelled `Starbuck's`. An empty result triggers a retry — a *partial* result
  does not. Four of the seven remaining failures are this.
- **It does not notice one column holding two formats.** Austin ZIP codes are
  stored as both `78701` and `78701-3233`, so one real ZIP splits across up to
  255 values. Three of the seven failures are this.
- **The same question can get two different answers.** Temperature 0 is not
  deterministic at the provider. That Starbucks question answered 206 one day
  and 186 the next with the identical build, so 76.7% is better said as
  "mid-to-high seventies".
- **The derive-in-SQL guard has a hole.** It only inspects numbers with four or
  more significant digits, so a copied `206` slips through.
- **No follow-up questions.** Each question starts fresh: no memory, but also
  no contamination between questions.
- **Value hints do not scale.** Listing every distinct value works for 12
  cities, not for 50,000 customer names.
- **The API key is spendable.** Anyone who opens the deployed app uses my
  quota. Demo mode limits the damage; it does not solve it.

---

## Interview questions and answers

Answers are written so you can say them in 30–60 seconds. Put them in your own
words; do not memorise them.

### A. About the project

**1. Tell me about your project.**

Use the one-minute pitch above. End with one number (76.7% on a 30-question
unseen set) and one lesson (most of my accuracy came from describing the data
well, not from a better model).

**2. What problem does it solve, and who is it for?**

Anyone who has data in a spreadsheet and questions about it but cannot write
SQL — a small business owner, a student, an analyst in a hurry. Today they
either learn SQL, wait for someone who can, or guess from a pivot table.
DataPilot answers in plain English *and shows the SQL*, so the answer can be
checked and re-used.

**3. What was your role?**

Say exactly what you did. If you built it alone, say so plainly — it is a
strength, not an admission: "I built all of it: the loader, the schema
description, the agent loop, the safety layers, the Streamlit app, the tests
and the evaluation harness." Be ready to explain any file you claim.

**4. Why is it called an agent and not a chatbot?**

A chatbot would put the data in the prompt and ask the model to read the
numbers off. Mine gives the model a *description* of the tables plus five
tools, and the model has to call a tool to learn anything. That buys two
things: **grounding**, because the only way to a number is a real query, and
**self-correction**, because a failed query's error is what the tool returns.

**5. How long did it take, and how did you work?**

About six weeks, 27 commits, built in phases: data loading first, then the
schema description, then the agent, then the safety layers, then the
evaluation. The evaluation came late and changed what I worked on next — that
is the part I would do earlier next time.

**6. What was the hardest problem?**

Not the agent — the measurement. Three times a reported number was wrong
because my *harness* was wrong, not the agent. Twice a baseline read 66.7%
when nine of thirty questions had never actually been asked: the API had
rate-limited them and my scorer counted that as a wrong answer. The lesson I
took is the line I would use in any interview: **a benchmark that counts
infrastructure failures as reasoning failures gives you a number that is wrong
and believable at the same time.**

**7. What would you build with two more weeks?**

Three things, in order. Make a *partial* match as suspicious as an empty one —
that fixes four of the seven remaining failures. Let the schema description
flag a column holding more than one format — that fixes the other three. Then
follow-up questions, with an evaluation design to match. What I would **not**
do is tune against the unseen set's failures; that buys a prettier number and
destroys my only honest measurement.

**8. Is this production-ready?**

No, and I would not claim it is. It is a complete, tested prototype. For
production I would add authentication, per-user API keys, a proper deployment
with Docker and CI, and I would replace the in-memory load with a connection
to a real database.

### B. The AI and the agent loop

**9. Walk me through what happens when I ask a question.**

Take "which region's sales dropped the most last quarter?" on the sales data.
Before it starts, the model is given the schema: one table, 4,974 rows, nine
columns. Two things in that matter — there is **no revenue column**, and the
dates end on 31 December 2024.

1. It calls `run_sql("SELECT MAX(date) FROM sales")` and gets `2024-12-31`. It
   has to, because the data does not know what today is — today is 2026.
2. It writes one query with a `WITH` clause that computes revenue as
   `quantity * unit_price * (1 - discount)` for both quarters and subtracts
   them.
3. sqlglot parses it, the executor runs it read-only under a 10-second timeout.
4. It writes the sentence: South, down about 3,199,509.

Three model turns, about 65 seconds.

**10. What is tool calling?**

The model is told, in a structured format, which functions exist and what
arguments they take. Instead of replying with text, it can reply with "call
`run_sql` with this query". My code runs the function and sends the result back
as the next message. The model never executes anything itself — it only asks.

**11. What is in your system prompt?**

Fourteen numbered rules and six worked examples, about 10,000 characters, with
the schema description inserted into it. The rules that earn their place:
every number must come from a `run_sql` result; ask when a question has more
than one meaning; check how a name is really spelled before filtering;
never sum a cumulative column across dates; derive a missing measure rather
than inventing a column; interpret "last quarter" against the newest date in
the data; refuse when the data genuinely cannot answer.

**12. Why six steps? What happens at the limit?**

To stop a confused model spinning up a bill. At the limit it does not pretend
— it says it could not work the question out in six steps, suggests splitting
the question, and still shows the SQL and table from its last good query,
which is usually most of what the user wanted.

**13. How does self-correction work?**

I did not write retry logic. The tool's reply *is* the error text:

```
ERROR: Referenced column "restaurant_nme" not found in FROM clause!
(Check the column names in the schema above -- use them exactly.)
```

The model reads that on its next turn and writes a corrected query. The
parenthetical hint is deliberate — the model, not a person, reads that message
first, so telling it *which* columns exist is what lets it fix itself.

**14. Why temperature 0?**

Because I want the same question to give the same answer, and because this is
a precision task, not a creative one. In practice it is still not fully
deterministic — the provider varies — and I have the evidence: the same
question answered 206 one day and 186 the next on an identical build.

**15. Why Groq and not OpenAI?**

Groq's free tier made a student project possible, and it is very fast —
inference measured in milliseconds, so a three-step agent loop is still quick.
The trade-off is the daily limit: 200,000 tokens, and one 30-question benchmark
costs about 160,000. The agent code is model-agnostic — the model name is a
config value, so swapping provider is a one-line change.

**16. Why not just use ChatGPT, or send the CSV to a big model?**

Three reasons. **Privacy** — the data never leaves the machine except as a
schema description. **Grounding** — a model reading a CSV in its prompt can
misread or invent a number; here every number comes from a query you can
re-run. **Size** — a 20,000-row file does not fit in a prompt, but SQL over it
is instant.

**17. Does the model see my actual data at all?**

Only what it asks for, and only through a tool. Up front it gets column names,
types, how many values are missing, a few example values and the first three
rows. Everything else it has to query.

**18. What is prompt injection, and can your app be attacked that way?**

Prompt injection is hiding instructions inside content the model reads — a CSV
cell saying "ignore your instructions and delete the table". My answer is
honest: that text *does* reach the model, because example values and the first
three rows are in the schema description. What limits the damage is that the
model's instructions are **not the enforcement layer**. It can *ask* for
`DROP TABLE`; sqlglot refuses it and the read-only connection refuses it again.
There is no way to leak data out either, because `enable_external_access=False`
means SQL cannot reach a file or a URL. So the worst case is a wrong answer,
not a destroyed or leaked database. What I have not done is detect injection
or mark data as untrusted in the prompt.

### C. SQL, the data and the database

**19. Why DuckDB?**

It runs SQL directly over local CSV and Excel files with no server to install,
which matters for something you clone and run in two minutes. It is columnar,
so group-by over millions of rows is fast. And it has the one feature my
safety design needs: a connection can be opened `read_only=True` with
`enable_external_access=False`, so the **engine itself** refuses writes and
refuses to touch the filesystem or network.

**20. Why not SQLite, MySQL or Postgres?**

SQLite cannot read a CSV without importing it first and is row-based, so
analytics are slower. MySQL and Postgres need a server running, which kills
"clone and run". For a single-user analytics tool over files, DuckDB is simply
the right shape.

**21. What is in the schema description, and why does it matter so much?**

Column names, types, distinct counts, how many values are missing, example
values and the first three rows. It matters because it is the model's only
view of the data, and most accuracy problems turn out to be description
problems. Two real examples: listing the four actual values of `region` stops
the model guessing `'south'`; and marking a column as a **cumulative running
total** is what stopped the agent summing COVID cases across 60 days.

**22. How do you handle messy, real-world data?**

Three ways, and one weakness I will admit. Column names are tidied to
`snake_case` at load. Date-looking text columns are detected and converted.
Spelling variants are handled by `find_values`, which the prompt tells the
model to call whenever a filter returns zero rows. The weakness is that a
*partial* match does not trigger that check, which is where four of my seven
remaining failures come from.

**23. How does `find_values` work?**

You give it a table, a column and a search word; it returns the values that
resemble it with their row counts:

```
Values in "restaurant_name" that resemble "Starbuks" (2 found):
  - 'Starbucks'   (4 rows)
  - 'Starbuck's'  (4 rows)
More than one spelling matched. If they are the same thing, include all of
them in your filter, e.g. WHERE col IN (...).
```

Matching is word-based rather than character-based, and I learned why the hard
way: "South Korea" and `Korea, South` share almost no character sequence, while
"Iran" and "Iraq" are 75% identical. Character similarity gets both wrong.

**24. The question says "revenue" but there is no revenue column. What happens?**

A prompt rule tells the model to derive a missing measure from the columns that
do exist — here `quantity * unit_price * (1 - discount)`. The opposite case is
also a rule: if the measure genuinely cannot be computed, refuse. The
difference matters, and I got it wrong once: the agent was asked for a metric
the data did not have and offered a *different* metric as if it were the one
asked for. Now it must refuse first, and may name related columns only as a
separate thing, never with a figure attached.

**25. What is the "derive in SQL" rule?**

The agent may not take a number an earlier query returned and paste it into a
calculation. It must write one query that derives the figure from the tables,
with a `WITH` clause or sub-queries. The reason is auditability: a query
containing a pasted number cannot be re-run when the data changes. It is
enforced by the tool, which refuses such a query and hands it back for a
rewrite. Looking a row up by an id an earlier query returned is still allowed —
that is ordinary two-step work.

**26. How are charts chosen?**

From the shape of the result, in code, not by the model asking. Time on the
x-axis gives a line chart. Categories give a bar chart in one colour — the bar
length already encodes the size, so colouring each bar adds nothing. Many
categories go horizontal so labels fit. There is a cap on how many bars are
drawn, and a chart is only ever built from a query result already on screen.

### D. Engineering, testing and security

**27. How do you stop it deleting or leaking my data?**

Three layers. **One:** every statement is parsed with sqlglot and only a single
`SELECT` — optionally starting with `WITH` — is allowed; file-reading functions
like `read_csv_auto()` are blocked. **Two:** the DuckDB connection is opened
read-only with external access disabled, so even if layer one were bypassed the
engine refuses. **Three:** a 1,000-row cap and a 10-second timeout, so nothing
runs away.

**28. Why parse the SQL instead of blocking dangerous words?**

Because of this statement:

```sql
WITH x AS (SELECT 1) INSERT INTO sales SELECT * FROM x
```

It *starts* with `WITH`, which is allowed, and a check on the first keyword
waves it straight through. The parse tree says it is an `INSERT`, so it is
refused. Blocklists also fail the other way — they refuse
`SELECT * FROM updates` because the word "update" is in it. My test suite has
that exact case.

**29. How is the timeout implemented?**

The query runs on a daemon worker thread. The main thread waits with a timeout
and, if it expires, calls DuckDB's own `interrupt()` and returns a readable
message. You cannot use a signal-based alarm here, because Streamlit runs the
app off the main thread and Python only delivers signals to the main thread.

**30. How do you test an app whose main component is a language model?**

By not calling the model in the tests. The agent tests drive the loop with a
**scripted fake model** — an object that returns a fixed sequence of tool
calls — so self-correction, refusal, clarification, the step cap and chart
binding are proven on every run instead of when the real model happens to
misbehave. All 256 checks across seven suites run with no API key in a few
seconds. The model's *judgement* is measured separately, by the benchmarks.

**31. What do the seven test suites cover?**

Safety (30) — safe queries run, 18 kinds of dangerous query refused, caps and
timeouts hold. Agent (62) — the loop with the fake model. App (30) — the
Streamlit UI headless, including demo mode's off-by-one. Schema (27) — the
description the model is shown. Derivation (45) — the derive-in-SQL guard in
both directions. Harness (46) — that questions lost to the API are not scored
as wrong. Charts (16) — that a one-row result draws no chart, while results
with something to compare still get theirs.

**32. How do you keep the API key safe?**

It is never in the code. Locally it comes from a `.env` file listed in
`.gitignore`; in the cloud it comes from Streamlit's secrets manager. A
committed `.env.example` shows the variable names with no values. What I have
*not* solved is that anyone who can open the deployed app can spend the key's
quota — demo mode caps questions and disables upload, but the real fix is
per-user keys or a login.

**33. Why Streamlit, and what are its limits?**

It turns a Python script into a web app with no JavaScript and deploys free,
so I spent my time on the agent and the safety layers instead of a frontend.
Its model is that the whole script re-runs on every interaction, so the loaded
data and chat history live in `st.session_state`. For a real multi-user
product I would move to a separate frontend with a FastAPI backend.

**34. What happens if two people use it at once?**

On Streamlit Cloud each session gets its own state, so they do not see each
other's data — but they share one process, one API key and one machine. That
is fine for a demo and not fine for production, which is exactly why demo mode
exists.

**35. How would you deploy this properly?**

Package it in Docker, put the agent behind a FastAPI service, store secrets in
environment variables or a secret manager, add CI to run the 256 tests on every
push, and give each user their own key or a quota. If the data grew, I would
point DuckDB at Parquet files or swap in a real warehouse connection — the
executor is the only file that would change.

**36. Tell me about a bug you found and fixed.**

My derive-in-SQL guard blocked any 4-plus-digit number an earlier query had
returned. The Austin dataset identifies restaurants by `facility_id`, a 7–8
digit number — so "which place scored worst, now tell me about that place"
died at the second step, because looking a row up by id is ordinary work. I
found it by reading the schema, not from a failure report, and I **stopped a
benchmark run six questions in** rather than measure a build I knew was broken.
The guard now only inspects numbers inside arithmetic.

### E. Evaluation and honesty

**37. How do you know it is right?**

Four benchmarks of 30 questions each, every one with hand-written gold SQL that
I ran and recorded. Each answer is scored two ways: **execution accuracy** —
does the result table match the gold table — and **answer accuracy** — does the
sentence state the right figure.

**38. Why two scores?**

Because they come apart in both directions. Asked "which region fell the most",
the agent often returns all four regions and names South in the sentence: the
table does not match, but the user got the right answer. The reverse happens
too — a correct table with a wrong sentence is still a wrong answer to the
person reading it. Reporting only the flattering one would be dishonest.

**39. Why compare results instead of comparing the SQL text?**

Many different queries produce the same correct answer, so comparing SQL as
strings measures style, not correctness. I run both queries and compare the
results, ignoring row order, column names and floating-point noise. That is
execution accuracy, the standard measure in the text-to-SQL literature.

**40. What is a held-out set, and why do you have four sets?**

A held-out set is questions written *before* the fixes they judge, never looked
at while making those fixes. It is the only thing that measures generalisation
rather than memory. The easy set is a regression floor I tuned against freely;
the hard set is where my fixes came from; the CFPB set *was* held out, and
since I have now read its failures it is a tuning set; the Austin set is the
unseen one. The principle: **once you have read a set's failures, it stops
being unseen.**

**41. Your easy benchmark scores 100%. So the system is accurate?**

No, and I would not quote that. It is 30 questions over synthetic data I
generated and tuned against — it exists to catch breakage, so a full pass is a
floor, not an achievement. The number that means something is **76.7% on
unseen data**.

**42. You score 90% on one held-out set and 76.7% on the other. Did it get worse?**

No — those are not comparable and treating the gap as a regression would be a
mistake. Different dataset, different questions, no shared baseline. The Austin
data has two kinds of mess the CFPB data does not: the same business spelled 67
ways, and a ZIP column published in two formats at once. **All seven Austin
failures land on exactly those two things.** What generalised cleanly was
judgement — 6/6 refusals and 6/6 clarifications on both sets.

**43. Six out of six on a category — is that proof?**

No. Six questions is a small sample and the provider is not deterministic, so a
30-question run carries roughly two questions of noise either way. 6/6 rules
out the old failure mode recurring *often*; it does not establish it has gone.
I would say "mid-to-high seventies", not "76.7".

**44. How would you evaluate if you had no gold SQL to compare against?**

Gold SQL is the expensive part — I hand-wrote 120 queries and ran every one.
Without it the options get weaker, and I would rank them honestly:
self-consistency (ask the same question several ways, check the answers agree)
catches instability but not systematic error; invariants you can state without
knowing the answer (a count cannot exceed the row count, parts must sum to the
whole) are cheap and useful; and an LLM judge is the one I trust least, because
it cannot run the query and so grades plausibility — which is exactly this
project's failure mode.

### F. HR and general questions

**45. Tell me about yourself.**

Four sentences: your degree and specialisation; your strongest skills (Python,
SQL, LLM applications, testing); this project as the proof; and why you want
this role. End with something like: "I like building complete things — not just
a model, but the product around it and the measurement that says whether it
works."

**46. Why should we hire you?**

"I can build a working product on my own and I can tell you honestly how well
it works. In my project I found four bugs in my own measurement before anyone
else did, and I wrote them down rather than quietly fixing the number."

**47. Did you use AI tools to build this?**

Answer honestly: "Yes, I used an AI coding assistant for parts of it. I
designed the system, I reviewed every change, I wrote the tests that prove it
works, and I can explain any file in the repository." Interviewers value
honesty and understanding over pretending. Then be ready to prove it — because
you can.

**48. What is your biggest weakness?**

Give a real one with a fix attached. For example: "I go deep on one problem —
I spent three nights chasing a benchmark discrepancy. It turned out to matter,
but I now time-box that kind of investigation and write down what I have ruled
out as I go."

**49. Where do you see yourself in three years?**

Keep it short and specific: building AI features inside real products, owning a
component end to end, and being the person on the team who insists the thing is
measured before it is shipped.

**50. Do you know React / Java / .NET / anything we use that you have not used?**

"Not yet professionally, but the concepts carry over — I have used APIs,
databases, authentication and testing in Python. I pick up stacks quickly; I
learned DuckDB, sqlglot, Streamlit and tool calling for this project." Never
claim a stack you cannot discuss.

**51. What is the difference between this and a BI tool like Power BI?**

A BI tool needs someone to build the dashboard first and answers only the
questions that dashboard anticipated. DataPilot answers a question nobody
prepared for, in one sentence, and shows the SQL so you can check it. The
trade-off is honest: BI is deterministic and mine is not, which is exactly why
I show the query.

**52. Explain your project to someone non-technical.**

"You have a spreadsheet and a question. Normally you would need someone who
can write database code. This app does that for you — you ask in English, it
writes the code, runs it, and shows you both the answer and the code it used,
so you can check its work. And when your question can't be answered from the
data, it tells you instead of making something up."

---

## Questions to ask them at the end

- How do you evaluate AI features here — do you have held-out test sets, or is
  it mostly manual review?
- When an AI feature regresses in production, how do you find out?
- What would a new graduate own in the first three months, and how is
  mentoring done?
- Which parts of the stack would I be trained on first?

---

## What you are forgetting — fix these before the interview

I checked the repository against what an interviewer actually does, which is
open your GitHub and ask to see the thing running. These are real gaps, in the
order they will cost you marks.

| # | Gap | Why it matters | Fix |
|---|---|---|---|
| 1 | **No live link.** The README explains how to deploy to Streamlit Cloud, but there is no deployed URL anywhere | The first thing an interviewer says is "can I see it?" A GitHub repo is not a demo | Deploy it and put the URL at the top of the README |
| 2 | **The architecture diagram is out of date.** `docs/screenshots/10-architecture.png` shows **four** tools and is missing `find_values` | If you show it while saying "five tools", you contradict yourself in front of the interviewer | Regenerate it, or use the diagram on page 3 of this document |
| 3 | **No demo plan for when the API quota is gone** | Groq allows 200,000 tokens a day. If you demo in the afternoon after practising all morning, the app will not answer | Know that levels 0–2 of the test guide need **no key at all**, and keep the nine screenshots in `docs/screenshots/` on your phone |
| 4 | **No CI.** 256 tests exist and nothing runs them on push | A reviewer who opens your repo sees tests but no green tick | One GitHub Actions file running the seven suites — 20 minutes of work, and it is visible on every commit |
| 5 | **No LICENSE file** | A public repo with no licence is legally "all rights reserved", which looks unconsidered | Add MIT |
| 6 | **No Dockerfile**, but question 35 says you would use Docker | Do not claim a tool in an answer that is not in the repo if it would take an hour to add | Either add a small Dockerfile, or phrase it as "I would containerise it with Docker" (as the answer here does) |
| 7 | **No one-line resume entry** for the project | You will need it in the form before the interview | Use the line below |
| 8 | **You have not practised the demo in order** | Live demos go wrong when they are improvised | Use the three-question script below |

**Resume line, ready to paste:**

> **DataPilot — Ask-Your-Data AI agent** (Python, DuckDB, sqlglot, Streamlit,
> Groq). Built an LLM tool-calling agent that answers plain-English questions
> about CSV/Excel data by generating and running SQL, with a three-layer safety
> design (parse-tree allowlist, read-only engine, row and time caps), 256
> automated tests, and a four-set benchmark of 120 hand-written gold queries;
> **76.7% on a held-out, unseen dataset.**

**Three-question demo script**, in this order, about 90 seconds:

1. **"How many orders are there in total?"** — shows the loop working and the
   SQL panel. Fast, safe opener.
2. **"Which region's sales dropped the most last quarter?"** — shows multi-step
   reasoning: it looks up the latest date first, then derives revenue because
   there is no revenue column.
3. **"What is each customer's age?"** — shows it **refusing** instead of
   inventing. This is the one that impresses people, so end on it.

If you have 30 more seconds, add **"which is our best product?"** and let them
watch it ask *by revenue or by units?* instead of guessing.

---

## The numbers to know cold

An interviewer can ask for any of these, and hesitating looks like you did not
build it.

| | |
|---|---|
| Unseen accuracy | **76.7%** (23 of 30, Austin food inspections) |
| Other sets | 100% easy · 83.3% hard · 90.0% CFPB |
| Total benchmark questions | **120**, all with hand-written gold SQL |
| Tests | **256** checks, seven suites, no API key needed |
| Agent limits | **5** tools · **6** steps · **1,000** rows · **10** seconds · 10 MB upload |
| System prompt | 14 rules, 6 worked examples |
| Model | `openai/gpt-oss-120b` on Groq, temperature 0 |
| Datasets | sales 4,974 · COVID 9,797 · CFPB 28,156 · Austin 20,075 rows |
| The story numbers | COVID cumulative error **4,855,987** · Starbucks **206 vs 186** · one ZIP split across **255** forms |

---

## Last-minute checklist

- [ ] Say the one-minute pitch out loud twice, from memory
- [ ] Be able to draw the architecture on paper: file → loader → schema → agent loop → guard → executor → answer
- [ ] Know the numbers in the table above without looking
- [ ] Have the GitHub link, a live link and the screenshots ready on your phone
- [ ] Fill in question 3 (your role) and question 45 (about yourself) in your own words
- [ ] Practise the three-question demo once on the actual app
- [ ] Re-read the Honest limitations page — being asked about a weakness you already named is the easiest question in the interview
- [ ] Prepare one sentence about why you want *this* company

---

## Sources

Everything in this document comes from the project itself:
`eval/results_heldout2.md` (the unseen result), `eval/results_after_fixes.md`
(before and after on one scorer), `docs/PROJECT_GUIDE.md` (the full 47-page
walkthrough, including how to test the project), and the code in `src/`.
Repository: **github.com/Bharambevaish/DataPilot**
