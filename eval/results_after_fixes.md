# After the fixes — what is measured, and what is blocked

**Status: the fixes are built and unit-tested. The before/after benchmark numbers are
not yet measurable — the Groq free tier's daily token budget is too small to run them.**

This file reports that honestly rather than filling the table with guesses.

---

## Why the measurement is blocked

Groq's free tier has two separate limits. Only one of them appears in the HTTP response
headers, which is why this took three attempts to diagnose:

| Limit | Value | In the headers? |
|---|---|---|
| Tokens per minute (TPM) | 8,000 | yes — and it read a healthy 7,923 free the whole time |
| **Tokens per day (TPD)** | **200,000** | **no — only in the error message body** |

The actual error, captured directly:

```
Rate limit reached for model `openai/gpt-oss-120b` ... service tier `on_demand`
on tokens per day (TPD): Limit 200000, Used 197457, Requested 3094
```

The arithmetic, from a measured call (3,094 prompt tokens for one held-out question):

| | Tokens |
|---|---|
| One question (≈2 model turns + completions) | ~7,500 |
| **One 30-question run** | **~225,000** |
| Daily free-tier budget | 200,000 |
| The three remaining runs (held-out, hard, easy) | ~675,000 ≈ **3.4 days** |

**A single 30-question run costs more than the entire daily allowance.** No amount of
spacing or backoff changes this; the budget is daily, not per-minute.

The fixes themselves made this worse, and that is worth stating: the system prompt grew
from 2,902 to 6,911 characters (the four worked examples and the new rules), which is about
**+1,000 tokens on every single model call** — roughly 25% more tokens per question.

## What was wasted finding this out

Three separate measurement attempts were destroyed by this before it was diagnosed, and the
first two produced *plausible-looking but wrong numbers* rather than obvious errors:

1. The held-out before-run reported **66.7%** — of which 9 of its 10 "failures" were
   questions the API never answered. Corrected: 95.2% over 21 measured questions.
2. The hard baseline reported **66.7%** — one question was an API failure.
   Corrected: **69.0%** over 29 measured.
3. The first after-run failed on all 14 questions it reached, every one a rate limit.

This is the single most important lesson in this file: **a benchmark that counts
infrastructure failures as wrong answers reports a number that is both wrong and
believable.** Three fixes now prevent it recurring (see below).

---

## Measured numbers available right now

These are real and were not affected by the budget problem.

| Benchmark | Agent | Score | Notes |
|---|---|---|---|
| Easy set (30 q) | v1 baseline | 96.7% (29/30) | re-scored with the corrected scorer |
| Easy set (30 q) | v2 | 100% (30/30) | re-scored |
| Hard set, COVID (30 q) | **before fixes** | **69.0%** (20/29 measured) | ambiguous **0/6** |
| Held-out, CFPB (30 q) | **before fixes** | **95.2%** (20/21 measured) | 9 unmeasured, incl. 5 of 6 ambiguous |
| Any benchmark | **after fixes** | **not measured** | daily token budget exhausted |

### The honest reading of the easy set

Re-scoring with the corrected scorer moved the v1 baseline from 96.7% to **100%** — the same
as v2. So the easy-set "improvement" reported in an earlier round was **partly an artefact of
the scorer**, not a real gain. Both versions solve that set completely, which is why it was
replaced.

### Where the real headroom is

On the hard set the pre-fix agent scores **0 out of 6** on ambiguous questions: no
clarifying question, no decline, six confident guesses. That is the gap the fixes target, and
it is the only category with large, demonstrated headroom. Everything else on the held-out
set was already at or near 100% before any fix — which means **the realistic ceiling for
improvement on unseen data is much smaller than the gap to 85–90% might suggest.**

---

## The fixes that are built and tested (131 unit tests pass)

Measured behaviour, from unit tests against real data — not from the benchmark.

1. **Clarifying questions.** The agent can now return a question instead of a guess
   (`AgentAnswer.needs_clarification`), the UI renders it as a prompt to answer rather than
   as a failure, and the scorer counts it as correct for ambiguous questions.
2. **`find_values(column, search_text)`** — a 5th tool returning similar distinct values, so
   the agent can check a spelling before filtering and after any zero-row result. Verified:
   `Iran` returns `Iran` and `Iran (Islamic Republic of)` **without** dragging in `Iraq`;
   `South Korea` finds `Korea, South` and `Republic of Korea`; `Atlantis` returns nothing.
   Character-similarity scoring alone failed both of those cases, so it scores shared words
   first.
3. **Cumulative-column detection** in `schema.py`, marking running totals in the schema text
   with an explicit instruction never to SUM them across dates. Verified: on the COVID data it
   flags exactly `confirmed`, `deaths`, `recovered`, and nothing on the three other datasets.
   It needed a non-negative guard because `latitude` passes a pure monotonicity test at
   0.9855 against a 0.98 threshold.
4. **Four worked examples** in the prompt, on generic invented tables
   (`tickets`, `meter_readings`, `shipments`) — deliberately *not* the evaluation datasets.

### Three fixes so this measurement failure cannot recur silently

5. **Infrastructure failures are no longer scored as wrong answers.** `evaluate.py` marks
   them `SKIP / NOT MEASURED`, excludes them from every percentage, and prints how many were
   lost. A run that loses questions can no longer look like a run that got them wrong.
6. **The per-day limit is no longer retried.** It returns a `Retry-After` of several minutes
   and then refuses anyway, so retrying turned one dead question into an 8-minute stall.
7. **The two limits now give opposite advice to the user.** Telling someone to "wait a few
   seconds" when their daily allowance is gone sends them round a loop that cannot succeed.
   A latent bug was also fixed here: every wait was capped at 60s, truncating any
   `Retry-After` longer than that.

---

## What is needed to finish the measurement

The remaining work is four benchmark runs (held-out before — to reach the 9 unmeasured
behavioural questions — then held-out, hard and easy after). That is ~675,000 tokens.
Options, in order of how honest the resulting numbers would be:

1. **Run them across ~4 days** on the free tier, one benchmark per day. Costs nothing.
2. **Groq Dev Tier** (paid) — raises the daily cap and the whole set runs in about an hour.
3. **Halve each benchmark to 15 questions.** Fits roughly one run per day, but a 15-question
   set has ±13% noise on a single category, which is too coarse to detect the change in the
   6 ambiguous questions that actually matter. Not recommended.

A pre-fix agent is preserved as a git worktree at commit `21b2aab` so the before-run can be
reproduced exactly whenever budget allows.
