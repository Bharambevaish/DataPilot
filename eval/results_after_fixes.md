# After the fixes — measured before and after, on one scorer

Four benchmark runs, one per night, 4–7 December 2026. Every run completed in
full: **120 questions attempted, 120 measured, none lost to the API.**

**Model:** `openai/gpt-oss-120b` on Groq, temperature 0, 1 question at a time.
**Agent before:** commit `21b2aab`. **Agent after:** commit `087ce60`.
**Scorer:** every figure below is computed with the *current* scorer, including
the "before" runs, which were re-scored with `eval/rescore.py`. Mixing scorers was
a real error made during this work and is described at the end.

---

## Headline: the honest unseen number

| Benchmark | Before | After |
|---|---|---|
| Easy set (30 q) — regression check | 100% (30/30) | **100% (30/30)** |
| Hard set, COVID + sales (30 q) | 66.7% (20/30) | **83.3% (25/30)** |
| **Held-out set, CFPB (30 q)** | **83.3% (25/30)** | **90.0% (27/30)** |

The **held-out figure is the only one that means "unseen data"**. Its questions and
their failures were never used to choose or tune any fix. The hard set is *not*
unseen: its failures are what the fixes were built from, so its larger jump
(+16.6 points vs +6.7) is the expected result of having been studied, and should
not be quoted as generalisation.

**90.0% on unseen data** sits inside the 85–90% target. That is a true statement
and still an oversold one, for three reasons given under "What not to claim".

## By category

### Held-out set (CFPB complaints) — the unseen measurement

| Category | Before | After | |
|---|---|---|---|
| messy_values | 7/7 | 7/7 | — |
| typo | 4/4 | 4/4 | — |
| multi_step | 7/7 | 7/7 | — |
| **ambiguous** | **1/6** | **4/6** | **+3** |
| **impossible** | **6/6** | **5/6** | **−1** |
| **Overall** | **25/30** | **27/30** | **+2** |

### Hard set (COVID + sales) — the set the fixes were built from

| Category | Before | After | |
|---|---|---|---|
| messy_values | 5/7 | 6/7 | +1 |
| typo | 4/4 | 4/4 | — |
| **multi_step** | **5/7** | **4/7** | **−1** |
| **ambiguous** | **0/6** | **5/6** | **+5** |
| impossible | 6/6 | 6/6 | — |
| **Overall** | **20/30** | **25/30** | — |

### Easy set — regression check

100% before and after, in all four categories (easy 10/10, medium 10/10,
hard 7/7, unanswerable 3/3). The three unanswerable questions were still refused
outright, which is the specific thing worth checking: the new clarification rule
did **not** leak into questions that are perfectly clear.

## Questions not measured (excluded from every figure above, not counted as wrong)

| Run | Not measured | Why |
|---|---|---|
| hard-baseline, heldout-before2, heldout-after, hard-after, easy-after | 0 | — |

**Correction, made later.** This table once listed `mv4` in the hard baseline as
lost to the daily token cap, which is why the row above once read 20/29 (69.0%)
instead of 20/30 (66.7%). That was wrong, and it was my harness that was wrong,
not a judgement call: the agent wraps *both* an API failure and *its own step
cap* in the same sentence -- "I ran the query below and got a result, but could
not write the summary: ..." -- and the scorer matched on the wrapper. `mv4`'s
saved row shows 6 model turns over 57 seconds with no API error: the agent
simply gave up after six steps on "How many deaths were reported for Iran on 10
March 2020?". That is a reasoning failure, and it is the thing this benchmark
exists to count.

It is worth being clear about the direction of this mistake. Every other
scoring defect found in this project pushed a score **down** by counting
infrastructure failures as wrong answers. This one pushed a score **up**, by
counting a reasoning failure as an infrastructure failure, which is worse: a
number that is too low gets investigated, and a number that is too high gets
quoted. `eval/evaluate.py` now treats the step-cap message as an explicit
exception, and `tests/test_eval_resume.py` pins both directions.

Two earlier runs were discarded rather than reported: the first held-out
baseline lost **9 of 30** questions to the API, and its 66.7% was an artefact.
Re-scored with the current scorer it reads **20/21 measured (95.2%)**, which is
not a better result but a clearer one -- the 9 the API took were almost exactly
the ambiguous and impossible questions, the ones the agent was worst at, so what
survived was the easy remainder. A run that loses its hardest third is not a
measurement at either number, which is why it was re-run rather than re-scored.

## The gain has a mechanism, not just a number

This is the part that makes the ambiguous result credible rather than lucky,
and it replicates on both datasets:

| | Held-out before → after | Hard before → after |
|---|---|---|
| Clarifying questions asked | 0 → **4** | 0 → **5** |
| Confident guesses at ambiguous questions | 5 → **2** | 6 → **1** |

Example — *"Which company is the worst?"*

- **Before:** "Equifax received the highest number of complaints, with 2,049."
- **After:** "I need to check what you mean: 'worst' could refer to the company
  with the most complaints, the company with the lowest rate of timely
  responses, or the company with the highest share of disputed complaints."

### The cumulative-column fix, on the question that motivated it

`am1`, "How many cases were there in total?" — COVID counts are running totals:

| | SQL | Answer |
|---|---|---|
| Before | `SUM(confirmed)` over every date | **4,855,987** (~16× the truth) |
| After | `SUM(confirmed) WHERE report_date = MAX(...)` | **304,061** (correct) |

`am1` is **still scored wrong**, and correctly so: it is an ambiguous question and
the right behaviour is to ask "total as of when?", which the agent did not do.
The arithmetic is fixed; the behaviour is not. Reported this way because a
category score of 5/6 would otherwise hide both halves of the result.

---

## Every remaining failure, with its reason

### Held-out set (3 of 30)

**`hi4` — impossible — a genuine regression caused by a fix.**
"What is each company's customer satisfaction score?" The data has no such
column. Before, the agent refused. Now it asks a clarifying question that offers
*timely-response rate* as a stand-in for satisfaction. Offering a proxy under the
name the user asked for is worse than a plain refusal, because it sounds helpful.
The clarification rule has generalised into the refusal category. The distinction
it is missing: **ambiguous** means several valid readings exist in the data;
**impossible** means none do.

**`ha3` — ambiguous — still guesses.** "What's the response rate?" → answered
97.5% (timely responses ÷ all complaints) without flagging that "response rate"
could mean several things.

**`ha4` — ambiguous — still guesses.** "Show me the biggest problems." → listed
the most frequent `issue` values. Defensible, but "biggest" could mean most
frequent, most disputed, or most often untimely.

### Hard set (5 of 30)

**`ms5` — multi_step — the one regression here.** "On the last day in the data,
what percentage of all confirmed cases were in the three worst-affected
countries?" The agent wrote:

```sql
SELECT (146752.0 / 304061.0) * 100 AS pct
```

It hardcoded figures from an earlier step into the final query instead of
deriving them in SQL, and answered 48.3% where gold is 52.75%. Before, it wrote a
proper CTE and got it right. This is the most serious remaining defect: the SQL
shown to the user is not a query that computes the answer, so it cannot be
re-run or audited.

**`ms4` — multi_step — wrong both before and after.** Asks for two dates. The
agent answered "3 and 20"; gold is "3 and 22". It filters `confirmed > 1000` per
row instead of summing per country first, so countries split across provinces are
undercounted. *Before, the old scorer credited this answer* because it checked only
gold's first row — it was never right.

**`ms6` — multi_step — wrong both before and after.** Returns only the winning
region where gold returns growth for all four.

**`mv5` — messy_values — `find_values` half-worked.** "On how many separate days
does the data report South Korea?" The query now covers `'South Korea'` and
`'Korea, South'` — it did not before — but still misses `'Republic of Korea'`,
so the count is 59 instead of the gold figure. The fix helped and did not finish
the job.

**`am1` — ambiguous** — described above.

### Easy set (0 of 30)

---

## What not to claim

**1. +2 questions is within noise; the category shift is not.** The held-out
overall moved 25/30 → 27/30. On its own that is too small to defend. What *is*
defensible is the ambiguous category moving 1/6 → 4/6 **together with** the
mechanism counter going 0 → 4 clarifications, and the same pattern appearing
independently on the hard set (0/6 → 5/6, 0 → 5). Quote the behaviour change, not
the 6.7-point accuracy change.

**2. The provider is not deterministic at temperature 0.** `hs4` passed in one
held-out run and failed in another with the identical agent, questions and gold
SQL. A one- or two-question difference between runs is not evidence of anything.

**3. Four of five held-out categories had no headroom.** messy_values, typo and
multi_step were already 100% before any fix. The 90% figure is mostly carried by
work that predates these four fixes; they moved one category and broke one
question elsewhere.

**Net effect on unseen data, stated plainly:** the agent stopped guessing at 3 of
6 under-specified questions and started asking which reading was meant, at the
cost of one question where it should have refused outright and instead offered a
proxy measure. Everything else is unchanged.

## The methodology mistake worth recording

Three measurement attempts were destroyed before the cause was found, and the
first two produced *plausible but wrong* numbers rather than obvious errors:

1. Groq's free tier caps **tokens per day at 200,000**, and only the per-minute
   limit (8,000) appears in the response headers — the daily one is in the error
   body alone. Two baselines were reported as 66.7% because the scorer counted
   questions the API had refused as wrong answers.
2. A saved score is only comparable to a score from the **same scorer**. The hard
   baseline was scored before the multi-row answer-matching fix; comparing
   tonight's run against its saved verdicts invented a second multi_step
   regression that did not exist. `eval/rescore.py` exists for this and should be
   run *before* reading any before/after diff, not after.

Both now have guards: `evaluate.py` marks an API failure `NOT MEASURED` and keeps
it out of every percentage, and 15 tests in `tests/test_eval_resume.py` cover that
rule and the `--resume` support. 146 tests pass.

A benchmark that counts infrastructure failures as reasoning failures reports a
number that is wrong and believable at the same time. That is the single most
useful thing this exercise produced.
