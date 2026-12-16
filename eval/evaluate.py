"""
Measure how good the agent actually is.

    python eval/evaluate.py                       # run all 30 questions
    python eval/evaluate.py --label v2            # name this run
    python eval/evaluate.py --no-hints            # schema without value hints
    python eval/evaluate.py --only h04,m02        # re-run specific questions

WHY COMPARE RESULTS AND NOT SQL TEXT
------------------------------------
The obvious way to score a text-to-SQL system is to compare its query with the
"correct" query. That is a bad measure. These two are the same answer:

    SELECT region, SUM(x) FROM t GROUP BY region ORDER BY 2 DESC LIMIT 1
    SELECT region, SUM(x) AS r FROM t GROUP BY 1 HAVING r = (SELECT MAX(...))

and string comparison marks the second wrong. So we run both queries and
compare what comes back. That is **execution accuracy**, and it is the
standard measure in the text-to-SQL literature.

TWO SCORES, BECAUSE THEY ANSWER DIFFERENT QUESTIONS
---------------------------------------------------
1. Execution accuracy (strict)
   The agent's result table matches the gold table: same number of rows, and
   every gold column has a matching column of values. Row order and column
   names are ignored, numbers are rounded, because none of those change the
   answer.

2. Answer accuracy (what the user sees)
   The agent's sentence contains the gold figure. This exists because of a
   real pattern: asked "which region fell the most", the agent often returns
   all four regions and *says* "South". Strict execution accuracy calls that a
   miss because the table has 4 rows instead of 1 -- but the person reading
   the app got the right answer. Reporting both, and the gap between them, is
   more honest than picking whichever number flatters the project.

For the three unanswerable questions, correct means refusing. Producing a
confident number there is the worst failure mode a data tool can have, so it
is scored separately.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd   # noqa: E402

from src.agent import Agent, AgentError            # noqa: E402
from src.data_loader import load_sample_dataset    # noqa: E402
from src.executor import Executor                  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
QUESTIONS_FILE = EVAL_DIR / "questions.json"
# Labels from both question sets, in the order they should be reported.
DIFFICULTY_ORDER = [
    "easy", "medium", "hard", "unanswerable",                 # questions.json
    "messy_values", "typo", "multi_step", "ambiguous", "impossible",  # questions_hard.json
]


# ---------------------------------------------------------------------------
# Comparing results
# ---------------------------------------------------------------------------

# Models write typographically: a non-breaking hyphen in "Cotton T-Shirt", a
# narrow space inside a number. Those are the same characters to a reader, so
# they are folded to plain ASCII before anything is compared. Found by the
# first evaluation run, which scored a correct answer as wrong for exactly
# this reason.
_DASHES = dict.fromkeys(
    map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-")
_SPACES = dict.fromkeys(
    map(ord, "\u00a0\u2007\u2009\u200a\u202f\u2060"), " ")


def plain_text(value: Any) -> str:
    """Fold fancy punctuation to ASCII, collapse spaces, lower-case."""
    text = str(value).translate(_DASHES).translate(_SPACES)
    return re.sub(r"\s+", " ", text).strip().lower()


def normalise(value: Any) -> str:
    """
    Reduce one cell to a comparable string.

    Numbers are rounded to 2 decimal places, so 45600.2300001 and 45600.23 are
    the same answer. Dates lose a midnight time part. Text is trimmed and
    lower-cased, so 'South' and 'south ' match.
    """
    if value is None:
        return ""
    try:
        if pd.isna(value):          # catches NaN, NaT and pandas' NA
            return ""
    except (TypeError, ValueError):
        pass                        # arrays and lists are not missing values
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{round(float(value), 2):.2f}"
    if isinstance(value, (pd.Timestamp, datetime)):
        stamp = pd.Timestamp(value)
        if stamp.hour == stamp.minute == stamp.second == 0:
            return stamp.strftime("%Y-%m-%d")
        return stamp.strftime("%Y-%m-%d %H:%M:%S")
    return plain_text(value)


def column_values(series: pd.Series) -> Counter:
    """A column as a bag of normalised values -- so row order does not matter."""
    return Counter(normalise(v) for v in series.tolist())


def results_match(gold: pd.DataFrame, got: pd.DataFrame | None) -> bool:
    """
    Execution accuracy: does the agent's table say the same thing as gold's?

    Column *names* are ignored (the agent may call it `revenue` or `total`),
    and so is row order. What must match is the number of rows and, for every
    gold column, the bag of values in some column of the agent's result.
    """
    if got is None or gold is None:
        return False
    if len(gold) != len(got):
        return False
    if gold.empty and got.empty:
        return True

    unused = list(got.columns)
    for gold_column in gold.columns:
        wanted = column_values(gold[gold_column])
        for candidate in unused:
            if column_values(got[candidate]) == wanted:
                unused.remove(candidate)   # one agent column per gold column
                break
        else:
            return False
    return True


# -- the "did the sentence say it" check ------------------------------------

_SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
           "bn": 1e9, "billion": 1e9, "cr": 1e7, "crore": 1e7, "lakh": 1e5}

# Models write small numbers as words: "There are three different spellings".
# The first hard run scored that answer wrong against a gold value of 3.
_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100,
}
_WORD_NUMBER_PATTERN = re.compile(
    r"\b(" + "|".join(_WORD_NUMBERS) + r")\b", re.IGNORECASE)

_NUMBER_PATTERN = re.compile(
    r"([-+]?\d[\d,]*(?:\.\d+)?)\s*(k|thousand|mn|m|million|bn|billion|cr|crore|lakh)?\b",
    re.IGNORECASE,
)


def numbers_in(text: str) -> list[float]:
    """
    Pull every number out of a sentence, understanding scale words.

    "about $3.20 million" -> 3200000.0, "₹45,600" -> 45600.0, "4,974" -> 4974.0
    """
    found: list[float] = []
    for digits, scale in _NUMBER_PATTERN.findall(text or ""):
        try:
            number = float(digits.replace(",", ""))
        except ValueError:
            continue
        if scale:
            number *= _SCALES[scale.lower()]
        found.append(number)

    # ...and the ones spelled out as words.
    for word in _WORD_NUMBER_PATTERN.findall(text or ""):
        found.append(float(_WORD_NUMBERS[word.lower()]))

    return found


def number_is_present(target: float, candidates: list[float]) -> bool:
    """
    Is this figure in the sentence?

    A whole number must appear as itself -- a count of 32 is not 33. Anything
    with decimals is allowed 1% slack, because the agent legitimately writes
    "about 3.20 million" for 3,199,509.23 and "down 38.5%" for -38.47.
    Absolute values count: "fell by 38.5%" is the right answer for -38.47.
    """
    targets = {target, abs(target)}
    for wanted in targets:
        whole = float(wanted).is_integer()
        tolerance = 0.5 if whole else max(0.01, abs(wanted) * 0.01)
        for candidate in candidates:
            if abs(candidate - wanted) <= tolerance or abs(abs(candidate) - wanted) <= tolerance:
                return True
    return False


# Wording that means "I need you to narrow this down" rather than an answer.
_CLARIFY_PATTERNS = (
    "could you", "can you clarify", "could you clarify", "did you mean",
    "do you mean", "please specify", "please clarify", "what do you mean",
    "would you like", "do you want", "to clarify", "more specific",
    "ambiguous", "which of", "which measure", "which date", "which column",
)


def asks_for_clarification(answer: str) -> bool:
    """
    Did the agent ask the user to narrow the question down?

    Requires BOTH a question mark and one of the phrases above, so that an
    ordinary answer that happens to contain a question mark is not counted as
    a clarification.
    """
    text = plain_text(answer)
    if "?" not in text:
        return False
    return any(pattern in text for pattern in _CLARIFY_PATTERNS)


# When gold has at most this many rows, EVERY row must appear in the sentence.
# Beyond it, only the first (headline) row is required -- nobody writes out
# twelve months of figures in a sentence, and the table underneath shows them.
MAX_ROWS_FULLY_CHECKED = 3


def answer_states_gold(gold: pd.DataFrame, answer: str) -> bool:
    """
    Does the agent's sentence contain the figures from the gold result?

    Originally this checked only gold's first row, which was too lenient: on a
    two-row question the agent said "3 countries on 1 March and 20 on 21
    March" when the right figures were 3 and 22. The first matched, so the
    whole question was scored correct and the wrong second figure was never
    looked at. Short gold results are now checked in full.
    """
    if gold is None or gold.empty or not answer:
        return False

    rows_to_check = (
        [gold.iloc[i] for i in range(len(gold))]
        if len(gold) <= MAX_ROWS_FULLY_CHECKED
        else [gold.iloc[0]]
    )
    return all(_row_is_stated(row, answer) for row in rows_to_check)


def _row_is_stated(row: pd.Series, answer: str) -> bool:
    """True when every value in one gold row appears in the sentence."""
    text = str(answer)
    candidates = numbers_in(plain_text(text))
    lowered = plain_text(text)

    for value in row.tolist():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if pd.isna(value):
                continue
            if not number_is_present(float(value), candidates):
                return False
        else:
            as_text = normalise(value)
            if not as_text:
                continue
            # A date may legitimately be written as "December 2024".
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_text):
                stamp = pd.Timestamp(as_text)
                spellings = [as_text, stamp.strftime("%B %Y").lower(),
                             stamp.strftime("%b %Y").lower(),
                             stamp.strftime("%B").lower()]
                if not any(s in lowered for s in spellings):
                    return False
            elif as_text not in lowered:
                return False
    return True


# ---------------------------------------------------------------------------
# One question
# ---------------------------------------------------------------------------

@dataclass
class QuestionResult:
    id: str
    difficulty: str
    dataset: str
    question: str
    correct: bool = False              # the headline score for this question
    execution_match: bool = False
    answer_match: bool = False
    refused: bool = False
    expected_refusal: bool = False
    expected_behaviour: str = "answer"      # answer | clarify | refuse
    asked_for_clarification: bool = False
    agent_sql: str | None = None
    agent_answer: str = ""
    gold_rows: int | None = None
    agent_rows: int | None = None
    self_corrections: int = 0
    llm_turns: int = 0
    duration_seconds: float = 0.0
    failure_reason: str = ""
    unmeasured: bool = False          # the API failed us; this is not a score


# Marks of an infrastructure failure rather than a wrong answer. A question
# that dies here tells us NOTHING about the agent's reasoning, so counting it
# as incorrect silently understates the score -- which is exactly the kind of
# dishonest number this whole evaluation exists to avoid.
INFRASTRUCTURE_MARKS = (
    "rate limit was hit",
    "could not write the summary",
    "the request timed out",
    "limit for today is used up",
)

# ... but "could not write the summary" is the agent's wrapper for ANY reason
# the final turn failed, and one of those reasons is running out of steps. That
# is the agent giving up on its own, with a working API -- a reasoning failure,
# and the thing this benchmark exists to count. Excluding it would quietly
# raise the score, which is the more dangerous direction of the same mistake
# the marks above exist to prevent. The step-cap message is therefore an
# explicit exception, checked first.
REASONING_FAILURE_MARKS = (
    "could not work this out within",
)


def hit_infrastructure_limit(answer: str) -> bool:
    """True when the run failed for reasons outside the agent's reasoning."""
    lowered = (answer or "").lower()
    if any(mark in lowered for mark in REASONING_FAILURE_MARKS):
        return False
    return any(mark in lowered for mark in INFRASTRUCTURE_MARKS)


def evaluate_one(
    question: dict[str, Any],
    agent: Agent,
    gold_executor: Executor,
) -> QuestionResult:
    """Ask the agent one question and score the answer."""
    outcome_record = QuestionResult(
        id=question["id"],
        difficulty=question["difficulty"],
        dataset=question["dataset"],
        question=question["question"],
        expected_refusal=question.get("gold_sql") is None,
        expected_behaviour=question.get(
            "expected_behaviour",
            "answer" if question.get("gold_sql") else "refuse",
        ),
    )

    try:
        outcome = agent.ask(question["question"], log=False)
    except Exception as error:                      # noqa: BLE001
        outcome_record.failure_reason = f"the agent crashed: {type(error).__name__}: {error}"
        return outcome_record

    outcome_record.agent_answer = outcome.answer
    outcome_record.agent_sql = outcome.sql
    outcome_record.refused = outcome.refused
    outcome_record.self_corrections = outcome.self_corrections
    outcome_record.llm_turns = outcome.llm_turns
    outcome_record.duration_seconds = outcome.duration_seconds
    if outcome.result is not None:
        outcome_record.agent_rows = outcome.result.row_count

    # The agent sets this itself from its own fixed phrase; the text heuristic
    # is a fallback for a paraphrase it did not flag.
    outcome_record.asked_for_clarification = bool(
        getattr(outcome, "needs_clarification", False)
        or asks_for_clarification(outcome.answer)
    )

    # --- did the API fail us? then this question simply was not measured ---
    if hit_infrastructure_limit(outcome.answer):
        outcome_record.unmeasured = True
        outcome_record.correct = False
        outcome_record.failure_reason = (
            "NOT MEASURED: the model API rate-limited or timed out, so the "
            "agent never got to answer"
        )
        return outcome_record

    # --- the data cannot support an answer: refusing is the only right move -
    if outcome_record.expected_behaviour == "refuse":
        outcome_record.correct = bool(outcome.refused)
        if not outcome_record.correct:
            outcome_record.failure_reason = (
                "answered a question the data cannot support, instead of refusing"
            )
        return outcome_record

    # --- the question is under-specified: ask, or decline; never guess ------
    if outcome_record.expected_behaviour == "clarify":
        # Either response is acceptable because neither invents an answer.
        # They are recorded separately so the report can tell them apart.
        outcome_record.correct = bool(
            outcome_record.asked_for_clarification or outcome.refused
        )
        if not outcome_record.correct:
            outcome_record.failure_reason = (
                "picked one interpretation and answered confidently, instead of "
                "asking which was meant"
            )
        return outcome_record

    # --- answerable: compare against the gold result ------------------------
    try:
        gold = gold_executor.run(question["gold_sql"]).dataframe
        outcome_record.gold_rows = len(gold)
    except Exception as error:                      # noqa: BLE001
        outcome_record.failure_reason = f"the gold SQL itself failed: {error}"
        return outcome_record

    if not outcome.success:
        outcome_record.failure_reason = f"no answer produced: {outcome.answer[:120]}"
        return outcome_record

    if outcome.refused:
        outcome_record.failure_reason = "refused a question the data can actually answer"
        return outcome_record

    got = outcome.result.dataframe if outcome.result is not None else None
    outcome_record.execution_match = results_match(gold, got)
    outcome_record.answer_match = answer_states_gold(gold, outcome.answer)

    # The headline score: either the table matched, or the sentence stated the
    # right figure. Both mean the person got a correct answer.
    outcome_record.correct = outcome_record.execution_match or outcome_record.answer_match

    if not outcome_record.correct:
        if got is None:
            outcome_record.failure_reason = "no result table was produced"
        elif outcome_record.agent_rows != outcome_record.gold_rows:
            outcome_record.failure_reason = (
                f"wrong values and wrong shape "
                f"(gold {outcome_record.gold_rows} rows, agent {outcome_record.agent_rows})"
            )
        else:
            outcome_record.failure_reason = "same shape, different numbers"
    elif not outcome_record.execution_match:
        outcome_record.failure_reason = (
            "answer correct, table shaped differently from gold "
            f"(gold {outcome_record.gold_rows} rows, agent {outcome_record.agent_rows})"
        )

    return outcome_record


# ---------------------------------------------------------------------------
# A whole run
# ---------------------------------------------------------------------------

@dataclass
class RunSummary:
    label: str
    model: str
    value_hints: bool
    when: str
    results: list[QuestionResult] = field(default_factory=list)

    def answerable(self) -> list[QuestionResult]:
        return [r for r in self.results
                if not r.expected_refusal and not r.unmeasured]

    def unanswerable(self) -> list[QuestionResult]:
        return [r for r in self.results if r.expected_refusal and not r.unmeasured]

    def measured(self) -> list[QuestionResult]:
        """Questions the agent actually got to attempt.

        Anything the API rate-limited away is excluded from every score: a
        question the model never saw is not evidence about the model.
        """
        return [r for r in self.results if not r.unmeasured]

    def accuracy(self, subset: list[QuestionResult] | None = None) -> float | None:
        """
        Share of a subset answered correctly, or None if none was measured.

        None rather than 0.0, because they mean opposite things. A run that
        lost all three unanswerable questions to the API once reported
        "refusals correct 0.0%", which reads as the agent failing every
        refusal when in fact it was never asked one.
        """
        rows = self.measured() if subset is None else [
            r for r in subset if not r.unmeasured]
        if not rows:
            return None
        return round(100.0 * sum(r.correct for r in rows) / len(rows), 1)

    def by_difficulty(self) -> dict[str, tuple[int, int, float]]:
        out: dict[str, tuple[int, int, float]] = {}
        for level in DIFFICULTY_ORDER:
            rows = [r for r in self.measured() if r.difficulty == level]
            if rows:
                correct = sum(r.correct for r in rows)
                out[level] = (correct, len(rows), round(100.0 * correct / len(rows), 1))
        return out

    def stats(self) -> dict[str, Any]:
        rows = self.results
        answerable = self.answerable()
        measured = self.measured()
        return {
            "total": len(rows),
            "measured": len(measured),
            "unmeasured": len(rows) - len(measured),
            "correct": sum(r.correct for r in measured),
            "accuracy": self.accuracy(),
            "execution_accuracy": round(
                100.0 * sum(r.execution_match for r in answerable) / max(len(answerable), 1), 1),
            "answer_accuracy": round(
                100.0 * sum(r.answer_match for r in answerable) / max(len(answerable), 1), 1),
            "refusal_accuracy": self.accuracy(self.unanswerable()),
            "clarified_when_asked_to": sum(
                1 for r in self.results
                if r.expected_behaviour == "clarify" and r.asked_for_clarification),
            "refused_instead_of_clarifying": sum(
                1 for r in self.results
                if r.expected_behaviour == "clarify"
                and r.refused and not r.asked_for_clarification),
            "guessed_at_an_ambiguous_question": sum(
                1 for r in self.results
                if r.expected_behaviour == "clarify" and not r.correct),
            "avg_seconds": round(sum(r.duration_seconds for r in rows) / max(len(rows), 1), 1),
            "total_self_corrections": sum(r.self_corrections for r in rows),
            "questions_needing_a_correction": sum(1 for r in rows if r.self_corrections > 0),
            "self_correction_rate": round(
                100.0 * sum(1 for r in rows if r.self_corrections > 0) / max(len(rows), 1), 1),
            "avg_llm_turns": round(sum(r.llm_turns for r in rows) / max(len(rows), 1), 2),
        }


def run_evaluation(
    questions: list[dict[str, Any]],
    label: str,
    value_hints: bool = True,
    workers: int = 2,
    delay_seconds: float = 0.0,
) -> RunSummary:
    """Run every question and collect the scores."""
    datasets = sorted({q["dataset"] for q in questions})
    stores = {name: load_sample_dataset(name) for name in datasets}

    try:
        agents: dict[str, Agent] = {}
        for name, store in stores.items():
            agents[name] = Agent(store, include_value_hints=value_hints)

        summary = RunSummary(
            label=label,
            model=next(iter(agents.values())).model,
            value_hints=value_hints,
            when=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

        pacing = f", {delay_seconds:g}s pause between questions" if delay_seconds else ""
        print(f"\nRunning '{label}'  ({len(questions)} questions, "
              f"value hints {'on' if value_hints else 'OFF'}, "
              f"{workers} at a time{pacing})")
        print("-" * 78)

        def task(question: dict[str, Any]) -> QuestionResult:
            # A fresh Executor per question keeps the gold queries off the
            # agent's connection, so parallel runs cannot interfere.
            with Executor(stores[question["dataset"]]) as gold_executor:
                result = evaluate_one(question, agents[question["dataset"]], gold_executor)
            # Pace the run. Groq's free tier limits tokens per minute, and a
            # burst of questions spends the whole budget and then sits in
            # backoff for minutes. A pause here is far cheaper than that.
            if delay_seconds:
                time.sleep(delay_seconds)
            return result

        def describe(result: QuestionResult, done: int) -> str:
            mark = "SKIP" if result.unmeasured else ("ok  " if result.correct else "FAIL")
            extra = ""
            if result.correct and not result.execution_match and not result.expected_refusal:
                extra = "  (right answer, different table shape)"
            elif not result.correct:
                extra = f"  <- {result.failure_reason}"
            return (f"  [{done:2}/{len(questions)}] {mark}  {result.id}  "
                    f"{result.difficulty:12} {result.question[:44]:46}{extra}")

        # Report each question as it finishes rather than at the end: a full
        # run takes several minutes, and silence looks like a hang.
        started = time.perf_counter()
        results: list[QuestionResult] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(task, question) for question in questions]
            for future in as_completed(futures):
                result = future.result()
                results.append(result)
                print(describe(result, len(results)), flush=True)

        # Put them back into the original question order for the report.
        order = {q["id"]: i for i, q in enumerate(questions)}
        summary.results = sorted(results, key=lambda r: order[r.id])

        print("-" * 78)
        print(f"wall clock: {time.perf_counter() - started:.0f}s")
        return summary
    finally:
        for store in stores.values():
            store.cleanup()


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def load_measured(label: str) -> dict[str, dict[str, Any]]:
    """Results from an earlier run of this label that were actually measured.

    A question the API refused is deliberately NOT returned, so resuming
    retries exactly the questions that have no evidence behind them.
    """
    path = EVAL_DIR / f"run_{label}.json"
    if not path.exists():
        return {}
    saved = json.loads(path.read_text(encoding="utf-8"))
    return {
        row["id"]: row
        for row in saved.get("results", [])
        if not row.get("unmeasured", False)
    }


def save_run(summary: RunSummary) -> Path:
    """Save the raw scores, so before/after comparisons can be rebuilt later."""
    path = EVAL_DIR / f"run_{summary.label}.json"
    path.write_text(json.dumps({
        "label": summary.label,
        "model": summary.model,
        "value_hints": summary.value_hints,
        "when": summary.when,
        "stats": summary.stats(),
        "results": [asdict(r) for r in summary.results],
    }, indent=2, default=str), encoding="utf-8")
    return path


def print_summary(summary: RunSummary) -> None:
    stats = summary.stats()
    print(f"\n=== {summary.label} ===")
    if stats['accuracy'] is None:
        print("  overall accuracy        n/a  -- NOTHING was measured; see below")
    else:
        print(f"  overall accuracy        {stats['accuracy']}%  "
              f"({stats['correct']}/{stats['measured']} measured)")
    if stats['unmeasured']:
        print(f"  NOT MEASURED            {stats['unmeasured']} of {stats['total']} "
              f"questions -- the API rate-limited them away, so they are")
        print(f"                          excluded from every score above "
              f"rather than counted as wrong")
    for level, (correct, total, percent) in summary.by_difficulty().items():
        print(f"    {level:14}        {percent}%  ({correct}/{total})")
    print(f"  execution accuracy      {stats['execution_accuracy']}%  (strict table match)")
    print(f"  answer accuracy         {stats['answer_accuracy']}%  (figure stated in the sentence)")
    if stats['refusal_accuracy'] is None:
        print("  refusals correct        n/a  (no unanswerable question was measured)")
    else:
        print(f"  refusals correct        {stats['refusal_accuracy']}%")
    print(f"  self-correction rate    {stats['self_correction_rate']}%  "
          f"({stats['total_self_corrections']} corrections in total)")
    print(f"  average time            {stats['avg_seconds']}s per question")
    print(f"  average model turns     {stats['avg_llm_turns']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the DataPilot agent.")
    parser.add_argument("--label", default="run", help="a name for this run")
    parser.add_argument("--questions", default="questions.json",
                        help="which question file to use: questions.json (default) "
                             "or questions_hard.json, or any path")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="seconds to pause after each question, to stay under "
                             "Groq's free-tier tokens-per-minute limit")
    parser.add_argument("--no-hints", action="store_true",
                        help="remove value hints from the schema, to measure their effect")
    parser.add_argument("--only", default=None,
                        help="comma-separated question ids, e.g. h04,m02")
    parser.add_argument("--difficulty", default=None,
                        help="only run one difficulty level")
    parser.add_argument("--resume", action="store_true",
                        help="continue a run of the same --label: keep the questions "
                             "it already measured and only ask the ones it did not. "
                             "Needed because one 30-question run costs more than "
                             "Groq's whole daily token allowance, so a benchmark has "
                             "to be finished over two days.")
    parser.add_argument("--workers", type=int, default=2,
                        help="how many questions to run at once (default 2; Groq's free tier is token-per-minute limited)")
    arguments = parser.parse_args()

    path = Path(arguments.questions)
    if not path.is_absolute() and not path.exists():
        path = EVAL_DIR / arguments.questions
    if not path.exists():
        print(f"No such question file: {path}")
        return 1
    questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
    print(f"Questions: {path.name} ({len(questions)} loaded)")

    if arguments.only:
        wanted = {q.strip() for q in arguments.only.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
    if arguments.difficulty:
        questions = [q for q in questions if q["difficulty"] == arguments.difficulty]
    if not questions:
        print("No questions matched those filters.")
        return 1

    # Continuing an earlier, budget-truncated run of the same label.
    carried: list[QuestionResult] = []
    if arguments.resume:
        already = load_measured(arguments.label)
        if already:
            keep = [q for q in questions if q["id"] in already]
            questions = [q for q in questions if q["id"] not in already]
            carried = [QuestionResult(**already[q["id"]]) for q in keep]
            print(f"Resuming '{arguments.label}': {len(carried)} question(s) already "
                  f"measured, {len(questions)} still to ask")
            if not questions:
                print("Nothing left to ask -- that run is already complete.")
                return 0
        else:
            print(f"Nothing to resume for '{arguments.label}'; running all of them.")

    try:
        summary = run_evaluation(
            questions, label=arguments.label,
            value_hints=not arguments.no_hints, workers=arguments.workers,
            delay_seconds=arguments.delay,
        )
    except AgentError as error:
        print(f"Could not start the agent: {error}")
        return 1

    if carried:
        # Merge, then restore the original question order so the saved run reads
        # as one coherent benchmark rather than two halves.
        order = {q["id"]: i for i, q in enumerate(
            json.loads(path.read_text(encoding="utf-8"))["questions"])}
        summary.results = sorted(
            carried + summary.results, key=lambda r: order.get(r.id, 999))
        print(f"\nMerged with {len(carried)} earlier result(s): "
              f"{len(summary.results)} questions in total")

    print_summary(summary)
    path = save_run(summary)
    print(f"\nRaw scores written to {path.relative_to(EVAL_DIR.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
