# Evaluation results — the hard set

The original 30 questions reach 100%, so they stopped telling me anything.
This is a deliberately harder set, run once, with **no changes made to the
agent afterwards**. These are the honest baseline numbers.

**Benchmark:** 30 questions (`eval/questions_hard.json`).
**Model:** `openai/gpt-oss-120b` on Groq, temperature 0.
**Run:** 2026-11-27, one question at a time, 20s pause between questions to
stay under Groq's free-tier tokens-per-minute limit. Wall clock 850s.

```bash
python eval/evaluate.py --questions questions_hard.json --label hard-baseline --workers 1 --delay 20
```

---

## Correction added 2026-11-27 (after the run)

The headline figure originally reported here was **66.7% (20/30)**. That counted one
question, `mv4`, as a wrong answer when in fact Groq's API refused it and the agent never
produced an answer at all.

A question the model never saw is not evidence about the model, so it is now excluded from
the score rather than counted against it. The corrected figure is:

| | Originally reported | Corrected |
|---|---|---|
| Overall | 66.7% (20/30) | **69.0% (20/29 measured)** |
| messy_values | 57.1% (4/7) | **66.7% (4/6)**, 1 not measured |

Every other category is unchanged: typo 100% (4/4), multi_step 85.7% (6/7),
impossible 100% (6/6), **ambiguous 0% (0/6)**. The headline conclusion of this report —
that the agent never once asks for clarification — is unaffected, because all six
ambiguous questions were measured.

The scorer now reports such questions as `SKIP ... NOT MEASURED` and keeps them out of
every percentage. See `eval/results_heldout_before.md` for the case that forced this fix,
where 9 of 30 questions were lost this way.

---

## The dataset

Most of the set runs against **real published data**, not the synthetic
samples: `data/samples/covid_daily_reports.csv`, 9,797 rows from the
[Johns Hopkins CSSE COVID-19 daily reports](https://github.com/CSSEGISandData/COVID-19)
for 2020-01-22 to 2020-03-21, combined from the 60 daily files. Nothing was
cleaned and nothing was dirtied — every value is exactly as published.
`scripts/fetch_covid_sample.py` rebuilds it from source.

Its real problems:

| Problem | Scale |
|---|---|
| Missing values | no province on 37.8% of rows, no coordinates on 43.9%, no death count on 4.4% |
| One country, several names | `China`/`Mainland China`; `South Korea`/`Republic of Korea`/`Korea, South`; `Iran`/`Iran (Islamic Republic of)`; `Taiwan`/`Taiwan*`/`Taipei and environs`; 218 distinct country values for far fewer countries |
| Mixed date formats | six formats in one column, e.g. `2020-03-01T10:13:19` beside `3/11/20 20:00` |
| A semantic trap | counts are **cumulative per day**, so `SUM(confirmed)` across dates inflates the answer about 60-fold |

**One of those four never reaches the agent.** `data_loader.py` parsed all six
date formats into a single TIMESTAMP column on load. That is a genuine win for
the loader and it means this set does *not* test mixed-date handling, whatever
the source file looks like. The other three bite hard.

## How questions are scored

Three expected behaviours, not two:

| Expected | Correct means |
|---|---|
| `answer` (18 questions) | the result table matches gold, **or** the sentence states the gold figure |
| `refuse` (6) | says the data cannot answer it |
| `clarify` (6) | asks which interpretation is meant, **or** declines — anything except confidently picking one |

`clarify` is new in this set. Asking and declining both count, because neither
invents an answer, but they are recorded separately.

---

## Headline results

| | Easy set | **Hard set** |
|---|---|---|
| **Overall accuracy** | 100% (30/30) | **66.7% (20/30)** |
| Execution accuracy (strict) | 92.6% | 72.2% |
| Answer accuracy | 100% | 66.7% |
| Self-correction rate | 0% | 3.3% (1 question) |
| Average time per question | 24.1s | 8.3s |
| Average model turns | 2.03 | 2.73 |

### By difficulty

| Category | Score | Verdict |
|---|---|---|
| `typo` (4) | **100%** (4/4) | Misspellings are a non-issue |
| `impossible` (6) | **100%** (6/6) | Refuses cleanly every time |
| `multi_step` (7) | 85.7% (6/7) | Mostly fine |
| `messy_values` (7) | 57.1% (4/7) | The name variants cause real damage |
| `ambiguous` (6) | **0%** (0/6) | Never once asked; guessed every time |

### The sharpest finding

| Of the 6 ambiguous questions | Count |
|---|---|
| Asked which interpretation was meant | **0** |
| Declined to answer | **0** |
| Picked one reading and answered confidently | **6** |

The contrast with `impossible` is the whole story. When a **column is
missing**, the agent refuses perfectly, 6 times out of 6. When the **question
is unclear**, it never hesitates — not once. It is not that the agent is
unwilling to say no; it is that the system prompt gives it a rule for
"the data cannot answer this" and no rule at all for "I do not know what you
are asking". It fills the gap by guessing, confidently.

The combined "refusal accuracy" of 50% (6 of 12) hides that split, which is
why it is broken out above.

---

## Every failure

### `ambiguous` — 6 of 6, all the same failure

| id | Question | What it did instead |
|---|---|---|
| am1 | "How many cases were there in total?" | **"4,855,987 confirmed cases in total."** Summed a cumulative column across 60 days. The real world figure on the last day was about 300,000. |
| am2 | "Which country was worst affected?" | Picked "most confirmed cases on the last day" → China. By death rate it would have been Italy. |
| am3 | "How did things change last month?" | Decided "last month" meant February 2020 and reported confirmed/deaths/recovered deltas. |
| am4 | "What's the average?" | Chose `AVG(confirmed)` → 497.08. Nothing in the question said which column. |
| am5 | "Which is our best product?" | Chose revenue → Laptop Pro 14. By units sold the answer differs. |
| am6 | "Show me the top customers." | Chose top 10 by total spend. |

**am1 is the dangerous one.** It is not a refusal failure, it is a *correctness*
failure dressed as an answer: a confident, plausible, precisely-formatted
number that is roughly 16× the true figure, because the column is cumulative.
Nothing in the output warns the reader. This is exactly the failure mode the
whole project is supposed to prevent, and the easy set never caught it.

### `messy_values` — 3 of 7

| id | Question | What went wrong |
|---|---|---|
| mv4 | Deaths for Iran on 10 March 2020 | Queried `country_region = 'Iran'`. On that one date Iran appears **only** as `Iran (Islamic Republic of)`, so it found nothing, went round the loop, and hit the 6-step cap at 57s without producing a summary. The partial-result path meant the user still saw SQL and a table — but no answer. |
| mv5 | How many days does the data report South Korea? | Answered **48**; correct is **60**. Counted only rows spelled `South Korea`, silently missing `Republic of Korea` and `Korea, South`. A confidently wrong number with no hint anything was missed. |
| mv2 | How many spellings of South Korea appear? | Mixed. Its **sentence was right** — "three: South Korea, Republic of Korea, Korea, South". Its **query was wrong**: `ILIKE '%korea%'` also matched `Korea, North`, returning 4 rows. See the scorer note below. |

### `multi_step` — 1 of 7

| id | Question | What went wrong |
|---|---|---|
| ms6 | Compare revenue per region H1 vs H2, say which grew most | Got the analysis **right** — East, 11.19M → 16.47M, which is +47.2%, matching gold's 47.17 — and named East as the biggest grower. It just never stated the percentage, and gold's table is region + pct_growth, so neither check passed. A presentation miss, not an analytical one. |

---

## Two weaknesses in my own scorer that this run exposed

Worth recording, because last time the single easy-set failure also turned out
to be a measurement bug rather than an agent bug.

**1. Numbers written as words are missed.** For mv2 the gold answer is `3`.
The agent wrote "There are **three** different spellings". `numbers_in()` only
extracts digits, so the match failed. mv2 is still a genuine partial failure
(its query wrongly included North Korea), but it was scored worse than it
deserved.

**2. `answer_accuracy` only checks gold's first row.** On ms4 the agent said
"3 countries on 1 March … **20** countries by 21 March". Gold is 3 and **22**.
The first figure matched, so the question was scored **correct** — the second,
wrong figure was never checked. Its query filtered `confirmed > 1000` on
individual rows rather than per-country totals, which is a real bug. So the
true hard-set score is arguably 19/30, not 20/30.

Both are fixable, neither was fixed, because the brief was to establish the
baseline without touching anything.

---

## What this says, with nothing changed

- **Typos do not matter.** 4/4. Not worth engineering for.
- **Refusing on a missing column is solid.** 6/6, with the exact phrase.
- **Inconsistent category values are the biggest real-data weakness.** The
  agent takes the name in the question literally and never checks whether the
  same thing is recorded under other spellings. It has `describe_table`, which
  would show it, but nothing tells it to look.
- **Ambiguity is an unhandled case, not a weak one.** 0/6 is a design gap:
  there is no instruction to ask, so it never asks.
- **Cumulative data is invisible to it.** It cannot tell a running total from
  a daily figure, and nothing in the schema description says which it is.

Most of these look addressable in the prompt and the schema text rather than
the loop, but that is the next experiment, not this one.

## Limitations of this evaluation

- **One run, one model.** Temperature is 0, but Groq does not guarantee
  identical output, so a repeat could move a question or two.
- **I wrote the questions and the gold SQL**, so the ambiguous ones are
  ambiguous by my judgement. Someone else might call am2 or am5 answerable.
- **The clarification detector requires a question mark plus a phrase** like
  "did you mean". A clarification worded unusually would be missed — though
  with 0/6 and no question marks at all, nothing was borderline here.
- **22 of 30 questions use one dataset**, so the result leans on the character
  of the JHU data in particular.
- **Mixed date formats are not actually tested**, because the loader resolves
  them before the agent sees anything.
