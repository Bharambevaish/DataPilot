# Held-out test set — baseline, before any fixes

**Dataset:** CFPB Consumer Complaints, Jan–Mar 2015 (28,156 rows, `consumer_complaints.csv`)
**Questions:** `eval/questions_heldout.json` — 30 questions, same category mix as `questions_hard.json`
**Agent:** commit `21b2aab` — *before* the clarification, `find_values`, cumulative-column and few-shot fixes
**Scorer:** the corrected scorer (word-numbers and multi-row checking both fixed)
**Model:** `openai/gpt-oss-120b`, temperature 0
**Run:** 2026-11-27 13:45 UTC, 1 question at a time, 20s spacing

This set exists for one purpose: to be the number that was **never used to make a fix**.
The gold SQL for all 18 answerable questions was hand-checked against the data before the run.

---

## Headline result — and why it comes with a warning

| | |
|---|---|
| Questions attempted | 30 |
| **Actually measured** | **21** |
| Correct, of those measured | **20 → 95.2%** |
| **Not measured (API refused)** | **9** |

**This run is not a usable baseline for the categories that matter.** Groq's free tier has a
*per-day* token cap of 200,000. One 30-question run costs roughly 225,000 tokens, so the
budget ran out partway through — and because the questions run in order, what it ran out on
was the last two categories: **ambiguous and impossible**, the exact behaviours the fixes
target.

Those 9 questions produced no answer at all. They are recorded as *not measured* and excluded
from every percentage here, rather than counted as wrong. Counting an API failure as a
reasoning failure is how a benchmark quietly lies about itself; the first version of this run
reported **66.7%** for precisely that reason, and that figure should be discarded.

## By category (measured questions only)

| Category | Score | Not measured |
|---|---|---|
| messy_values | 7/7 — 100% | — |
| typo | 4/4 — 100% | — |
| multi_step | 6/7 — 86% | — |
| ambiguous | 1/1 — 100% | **5 of 6** |
| impossible | 2/2 — 100% | **4 of 6** |

Other measures over the measured set: execution accuracy 83.3%, answer accuracy 83.3%,
average 87.7s per question, average 2.23 model turns, 0 self-corrections.

## What this run does legitimately establish

- **Messy real-world values are handled well.** 7/7, including null-vs-empty-string
  distinctions, missing ZIP codes, and "which products never have a sub-product".
- **Typos in the question are a non-issue.** 4/4. `compny recieved the most complaits`,
  `Morgage`, `Califronia` all resolved correctly. The model's spelling tolerance covers this
  without help from the code.
- **Multi-step comparisons are the weak spot among answerable questions.** 6/7.
- **The agent declines rather than asks.** On the three behavioural questions that *were*
  measured, it got all three "right" — but every one by refusing outright
  (`cannot be answered from this data`), never by asking a clarifying question. For `ha5`
  ("Is this company doing well?") refusing is scored as acceptable because it does not invent
  an answer, but asking which company was meant would be the more useful response. This is
  the behaviour the clarification fix is meant to change.

## The one genuine reasoning failure

**`hs4` — multi_step.** "Compare the dispute rate for Mortgage complaints with Credit
reporting complaints, counting only complaints where the consumer answered."

Gold: Mortgage 85.71%, Credit reporting 71.11%. The agent reported ~86% and ~71% — the right
figures — but built its denominator with
`NOT consumer_disputed IS NULL AND consumer_disputed <> ''` while the gold SQL counts
`consumer_disputed IN ('Yes','No')`. On this data the two differ slightly, so the table did
not match exactly. Reason recorded: *same shape, different numbers*.

This is a real and instructive failure: the phrase "where the consumer answered" is itself
slightly ambiguous, and the agent chose a defensible reading that was not the gold reading.

## Status

The ambiguous and impossible categories on this set are **still unmeasured** on the
pre-fix agent. Re-running them requires token budget that the free tier does not have left
today. Until that re-run happens, the honest statement is:

> On the held-out set, the pre-fix agent scores 20/21 (95.2%) on the questions that were
> measured, but the measurement never reached 9 of the 12 behavioural questions, so the
> before/after comparison for clarification and refusal cannot yet be made.
