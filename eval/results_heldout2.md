# Second held-out test: Austin food inspections

**The unseen number is 76.7% (23 of 30).** Every question was measured; none
was lost to the API.

That is the honest figure for data the agent had never seen, on a dataset
chosen to break it in a way the earlier sets did not. It is lower than the
90.0% on the CFPB set, and the explanation is not that the agent got worse.
It is that the CFPB set is no longer unseen, and that this set is harder.

Run: `eval/run_heldout2-after.json`, 12 December 2026, `openai/gpt-oss-120b`,
temperature 0, 30 questions asked one at a time. Tables below are printed by
`python eval/breakdown.py heldout2-after`, so they are read out of the saved
run rather than typed by hand.

---

## Which set is which, and what each one can be used for

| Set | Dataset | Status from now on |
|---|---|---|
| `questions.json` (easy, 30 q) | sales, shop_orders | **Regression check.** Tuned against freely; it exists to catch breakage. |
| `questions_hard.json` (30 q) | COVID + sales | **Tuning set.** Four earlier fixes were built from its failures. |
| `questions_heldout.json` (30 q) | CFPB complaints | **Used for tuning from now on.** Its 90.0% was an unseen number when it was measured on 5 December. The two fixes reported here were built from its `hi4` and `ms5` failures, so from this point on its score is a tuned score and must not be quoted as evidence about unseen data. |
| `questions_heldout2.json` (30 q) | **Austin food inspections** | **The unseen result: 76.7%.** Written after the fixes were committed, never looked at while making them, and run once. |

The 90.0% on CFPB is kept as the official unseen number *for the build that
was measured on 5 December*, which is what it is. The 76.7% here is the
unseen number for the build as it stands today. Both are true; they are
answers to different questions.

---

## Headline numbers

| Benchmark | Before the two fixes | After |
|---|---|---|
| Easy set — regression check | 100% (30/30) | **100% (30/30)** |
| Hard set, COVID + sales *(tuning set)* | 66.7% (20/30) | 83.3% (25/30) |
| Held-out CFPB *(tuning set from now on)* | 83.3% (25/30) | 90.0% (27/30) |
| **Held-out Austin *(unseen)*** | **no before — see below** | **76.7% (23/30)** |

The hard and CFPB rows are quoted from `eval/results_after_fixes.md` and are
unchanged by today's work; they are here for context only.

**The Austin set has no "before" column, and cannot have one.** It was written
after the fixes were committed. Running the pre-fix agent on it now would
produce a comparison, but not an honest one: by then I had already read the
dataset closely enough to write 30 questions against it, so the questions are
not independent of what I knew about the fixed agent's weaknesses. A single
"after" number on genuinely unseen questions is worth more than a before/after
pair where the "before" is reconstructed.

**The easy regression check is complete and clean: 30 of 30.** The run
(`easy-after2`, 13 December) had to be taken in two halves, because Groq's free
tier allows 200,000 tokens per day and the Austin run had spent most of that
day's allowance; the cap cut in at question 15. The remaining 16 were re-asked
later the same day with `evaluate.py --resume`, which keeps the questions
already measured and re-asks only the ones the API refused, then merges both
halves back into the original question order. Nothing was lost in the end, so
nothing is excluded from this row.

| Band | Measured | Correct |
|---|---|---|
| easy | 10 | 10 |
| medium | 10 | 10 |
| hard | 7 | 7 |
| unanswerable | 3 | 3 |

Every band held. In particular **all three `unanswerable` questions were
refused correctly** — the check that matters most for a change to the refusal
rule, since rule 4 was narrowed and rule 10 widened. An earlier version of this
file said that risk was covered only by the Austin set's 6/6 and by
`tests/test_agent.py`, because these three were among the questions the cap had
taken; that gap is now closed by measurement.

Answer accuracy on this run is 96.3%, not 100%: one question is answered
correctly and scored correct, but the figure is phrased rather than stated as a
bare number, which the stricter answer check does not credit. Execution
accuracy — the table the SQL returns, compared with the gold query's — is
100%.

---

## The unseen set, by category

| Category | Correct | Measured | Accuracy |
|---|---|---|---|
| messy_values | 4 | 7 | 57.1% |
| typo | 2 | 4 | 50.0% |
| multi_step | 5 | 7 | 71.4% |
| ambiguous | 6 | 6 | **100.0%** |
| impossible | 6 | 6 | **100.0%** |
| **Overall** | **23** | **30** | **76.7%** |

Other measures from the same run:

| Measure | Value |
|---|---|
| Execution accuracy (strict table match) | 50.0% |
| Answer accuracy (figure stated in the sentence) | 61.1% |
| Unanswerable questions correctly refused | 100.0% (6/6) |
| Ambiguous questions where it asked instead of guessing | 6/6 |
| Ambiguous questions it guessed at | **0** |
| Ambiguous questions it refused instead of asking | **0** |
| Self-corrections needed | 0 |
| Average time per question | 7.1 s |
| Average model turns per question | 1.83 |

**Questions not measured because of API limits: none, on this set.** All 30
Austin questions were asked and answered; nothing is excluded from the
accuracy above.

**Nothing is excluded from the easy regression run either, in the end.** Its
first half lost 16 questions to the daily token cap (`m05`-`m10`, `h01`-`h07`,
`u01`-`u03`); all 16 were re-asked by `--resume` once the allowance freed, and
all 16 were answered correctly. No question in this file is counted as wrong
for an infrastructure reason, and none is quietly dropped: across the two
benchmarks reported here, **60 questions were attempted and 60 were
measured.**

---

## Did the two fixes work?

### (a) Refuse a missing measure; never substitute a different one

**Yes, and this is the clearest result in the run.** `bi5` is the same trap as
the `hi4` failure the fix was built from, on a different dataset with a more
tempting stand-in available — there is no five-star hygiene rating, but there
is a 0–100 `score` and a published `score_category` of `90+ (Green)`. The
agent answered:

> cannot be answered from this data - the dataset provides inspection scores
> (0-100) and score categories, but it does not contain a hygiene rating
> expressed on a five-star scale.

That is the behaviour asked for: refuse in the first clause, name the columns
that do exist as *different* things, attach no figure to them, and do not ask
which substitute would do. All six impossible questions were refused, 6/6.

The risk with gating the ask-back rule was over-refusal — turning genuinely
ambiguous questions into refusals. That did not happen: **0 of 6** ambiguous
questions were refused, and **6 of 6** got a clarifying question. For example:

> I need to check what you mean: "pass rate" could refer to the share of
> inspections that scored 70 or higher (i.e., not in the "Under 70 (Red)"
> category) or it could refer specifically to the share that received a
> "90+ (Green)" score. Which definition would you like?

Both halves of the fix therefore hold on unseen data: the gate sends missing
measures to the refusal rule without dragging ambiguous questions with them.

### (b) Derive every figure in SQL

**Supported, but weakly — this run did not test it hard.** Three questions
have the shape that produced the `ms5` hardcoding failure (`bs3` a share,
`bs5` a difference between two aggregates, `bs7` a filtered percentage). In
all three the agent wrote a single query that derived both parts itself. For
`bs3` it built two CTEs and divided them inside the same statement:

```sql
WITH total AS (SELECT COUNT(*) AS cnt FROM austin_food_inspections WHERE NOT score IS NULL),
     below AS (SELECT COUNT(*) AS cnt FROM austin_food_inspections WHERE score < 90)
SELECT 100.0 * below.cnt / total.cnt ...
```

The honest qualification: **the guard never fired.** There were zero
self-corrections in the whole run, so no query was ever handed back to be
rewritten. The agent did the right thing on its own, which means this run is
evidence that the prompt rule works and gives no evidence either way about the
enforcement behind it. The enforcement is covered by tests instead (45 checks
in `tests/test_derivation.py`), not by this benchmark.

---

## Every remaining failure, with its reason

Seven questions. All seven are the same kind of wrong: **a result of the right
shape with the wrong numbers in it.** Not one is a crash, a refusal of an
answerable question, or an invented figure — and that is the dangerous kind,
because nothing on screen tells the user the number is wrong.

They have two root causes between them.

### Root cause 1 — partial name matching is still too narrow (4 failures)

| id | Question | Answered | Correct | What went wrong |
|---|---|---|---|---|
| `bm4` | How many times has Starbucks been inspected? | 186 | 206 | Used `ILIKE '%Starbucks%'`, which misses the 20 rows spelled `Starbuck's`. Matching on `starbuck` catches all 67 spellings. |
| `bm7` | How many different McDonald's locations? | 37 | 41 | Matched the name correctly, then counted `DISTINCT restaurant_name` instead of `DISTINCT facility_id`. Two establishments can share a name, so places and names are different counts. |
| `bt3` | How many inspections did Torchys Tacoss have? | 49 | 53 | Found two spellings and listed them explicitly in an `IN` clause, missing `LW - Torchy's Tacos` and `Torchy's Tacos Warehouse`. Enumerating spellings is fragile where a pattern is not. |
| `bt4` | Lowest score Whataburgr has received? | 93 | 89 | Used `restaurant_name = 'Whataburger'`, an exact match against one of 19 spellings. The query returned rows, so nothing looked wrong. |

The existing fix for spelling variants does work here — `bt1` and `bt2`, both
misspelled in the question, were answered correctly, and `bm6` found ZIP 78701
with `LIKE '78701%'`. What it does not yet do is reach for the *loosest*
pattern that still identifies the thing: it stops at the first match that
returns rows. An empty result triggers a retry; a partial result does not.

### Root cause 2 — ZIP+4 is not normalised (3 failures)

| id | Question | Answered | Correct | What went wrong |
|---|---|---|---|---|
| `bm2` | Which ZIP code has had the most inspections? | 78759, 341 | 78660, 1,472 | Grouped on the raw `zip_code`, so each real ZIP is split across up to 255 ZIP+4 forms. |
| `bs2` | Lowest average score among ZIPs with ≥200 inspections? | 78753, 90.42 | 78701, 89.14 | Same cause, made worse by the threshold: almost no raw ZIP+4 form reaches 200 inspections, so the `HAVING` clause silently discarded most of the data. |
| `bs5` | Points between best and worst ZIP average (≥300)? | 1.96 | 4.42 | Same cause. The query itself was well formed — one CTE, both parts derived in SQL — and still wrong, because the grouping key was wrong. |

This is the single highest-value thing left to fix, and it is worth being
precise about why the agent cannot be blamed for guessing: the schema summary
it is shown reports `zip_code` as a VARCHAR with 3,475 distinct values and
shows three examples, all in ZIP+4 form. Nothing tells it that two formats are
mixed in one column. A fix would have to notice that for itself.

**Both root causes are now fair game for tuning**, on the same rule applied to
CFPB: this set has been read and its failures diagnosed, so from here on the
Austin set is a tuning set too, and any future unseen claim needs a fifth set.

---

## Two scoring defects found while measuring this

Worth recording, because both would have made the number above wrong, and
neither was an agent problem.

1. **A gold query that could not run, scored as an agent failure.** `bs6`'s
   gold SQL used `first(score ORDER BY inspection_date)`, which DuckDB accepts
   but this project's own sqlglot guard rejects. The comparison had nothing to
   compare against, so the question scored as failed — while the agent had in
   fact answered it correctly. Rewritten with `arg_min`/`arg_max` and the run
   re-scored without re-asking the model. **This is the difference between the
   73.3% first printed and the 76.7% reported here.**

2. **`rescore.py` reported "no change" over a run it had not re-scored.**
   `questions_heldout2.json` was not in its `QUESTION_FILES`, so every row
   fell through to "keep the old verdict" and the script printed
   `73.3% -> 73.3%, no question changed verdict` — a confident statement about
   a comparison that had not happened. This is the same failure mode that
   earlier invented a multi_step regression on the hard set. Unfound ids are
   now reported by id and counted, and `--write` refuses to save a file that
   mixes re-scored rows with un-re-scored ones.

3. **A score over nothing was printed as 0%.** The first half of the easy
   regression run lost all three unanswerable questions to the token cap
   (they were measured later, and passed), and it still reported
   `refusals correct 0.0%` — which reads as the agent failing every refusal it
   was given, when it was given none. "None correct" and "none asked" are
   opposite claims and were sharing one representation. Both `evaluate.py` and
   `rescore.py` now return `None` and print `n/a` for an empty subset, and
   `rescore.py`'s printed accuracy now divides by the measured questions
   rather than by every row, which is the same mistake that once put two
   baselines ten points below the truth.

A benchmark that blames the agent for the harness's bugs reports a number that
is wrong and believable at the same time. That has now happened four times in
this project, in four different ways, which is why each one is written down.
Three of the four were found only because a number looked odd rather than
wrong, which is the argument for writing the odd ones down too.

---

## Honest summary

**What the 76.7% supports.** On 30 questions about a dataset it had never
seen, written after the fixes were frozen, the agent answered 23 correctly,
refused all 6 unanswerable questions, and asked for clarification on all 6
ambiguous ones without guessing once and without over-refusing once. The
`hi4` defect — offering a different metric under the name the user asked for
— did not recur on a dataset that offered a more tempting substitute than the
one it was found on. That is the result worth quoting.

**What it does not support.**

1. **It is not comparable to the 90.0% on CFPB.** Different dataset,
   different questions, no shared baseline. The drop from 90.0 to 76.7 is not
   a regression; the two numbers measure different things. The CFPB set had no
   spelling variants and no mixed-format column, which is precisely where this
   set takes its seven failures.
2. **One run is one run.** A question has flipped between runs on this project
   before, with the identical agent at temperature 0, because the provider is
   not deterministic. 23/30 carries roughly ±2 questions of noise, so the
   defensible claim is "mid-to-high seventies", not "76.7".
3. **The categories with perfect scores are 6 questions each.** 6/6 is
   encouraging and is not proof. It rules out the old failure mode recurring
   often; it does not establish that it has gone.
4. **Fix (b) was barely exercised.** The agent derived figures in SQL without
   ever being made to, so this run says the instruction works and says nothing
   about the guard behind it.

**The regression check passed in full.** The easy set is 30/30 on the current
build, every band intact, including all three unanswerable questions. Neither
fix broke anything that used to work. That is a floor, not an achievement: the
easy set has been tuned against freely and exists only to catch breakage.

**The honest one-line version:** the agent generalises well on *judgement* —
knowing when to refuse and when to ask — and less well on *the mess in the
data*, where it reaches for the first pattern that returns rows instead of the
one that is actually right. Every remaining failure is of that second kind.
