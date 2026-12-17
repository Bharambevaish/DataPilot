"""
Tests for the evaluation harness's scoring honesty and resume support.

    python tests/test_eval_resume.py

No API key needed. These cover the two harness behaviours that exist because
Groq's free tier has a *daily* token cap of 200,000 while one 30-question run
costs roughly 225,000:

  * an API failure is recorded as NOT MEASURED and kept out of every
    percentage, instead of being counted as a wrong answer
  * --resume carries forward the questions that were measured and re-asks only
    the ones the API refused, so a benchmark can be finished over two days

The first of these matters most. A benchmark that scores infrastructure
failures as reasoning failures reports a number that is wrong AND believable:
two baselines were reported as 66.7% for exactly that reason.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import evaluate as E                                     # noqa: E402

PASSED = 0
FAILED = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"  PASS  {label}")
    else:
        FAILED += 1
        print(f"  FAIL  {label}  {detail}")


# ---------------------------------------------------------------------------
# 1. An API failure is not a wrong answer
# ---------------------------------------------------------------------------

def test_infrastructure_failures_are_not_scored() -> None:
    print("\n1. A question the API refused is excluded, not counted wrong")

    # Real message text seen from the live API during the benchmark runs.
    for text in ("Groq's rate limit was hit. Wait a few seconds and ask again.",
                 "Groq's free-tier limit for today is used up (200,000 tokens per day).",
                 "I ran the query below and got a result, but could not write the "
                 "summary: Groq's rate limit was hit."):
        check(f"recognised as infrastructure: {text[:40]}...",
              E.hit_infrastructure_limit(text))

    check("a normal answer is NOT called an infrastructure failure",
          not E.hit_infrastructure_limit("There were 421 complaints with no state."))
    check("a refusal is NOT called an infrastructure failure",
          not E.hit_infrastructure_limit(
              "cannot be answered from this data - there is no such column."))

    # Four questions: two measured (one right, one wrong), two lost to the API.
    rows = [
        E.QuestionResult(id="q1", difficulty="easy", dataset="d", question="a",
                         correct=True),
        E.QuestionResult(id="q2", difficulty="easy", dataset="d", question="b",
                         correct=False),
        E.QuestionResult(id="q3", difficulty="ambiguous", dataset="d", question="c",
                         correct=False, unmeasured=True),
        E.QuestionResult(id="q4", difficulty="impossible", dataset="d", question="d",
                         correct=False, unmeasured=True),
    ]
    summary = E.RunSummary(label="t", model="m", value_hints=True, when="now",
                           results=rows)
    stats = summary.stats()

    check("only the measured questions are scored", stats["measured"] == 2, str(stats))
    check("the lost ones are reported separately", stats["unmeasured"] == 2, str(stats))
    check("accuracy is 1 of 2 measured, not 1 of 4",
          stats["accuracy"] == 50.0, f"got {stats['accuracy']}")
    check("the total still records all four", stats["total"] == 4, str(stats))
    # The categories that were lost must not appear as 0% -- that would read as
    # "the agent failed at ambiguity" when it was never asked.
    levels = summary.by_difficulty()
    check("a wholly unmeasured category is absent, not shown as 0%",
          "ambiguous" not in levels and "impossible" not in levels, str(levels))


# ---------------------------------------------------------------------------
# 2. Resuming a run truncated by the daily cap
# ---------------------------------------------------------------------------

def test_resume_retries_only_what_was_lost() -> None:
    print("\n2. --resume keeps measured answers and re-asks only the lost ones")

    saved = {
        "label": "zz-resume-test", "model": "m", "value_hints": True,
        "when": "now", "stats": {},
        "results": [
            {"id": "q1", "difficulty": "easy", "dataset": "d", "question": "a",
             "correct": True, "unmeasured": False},
            {"id": "q2", "difficulty": "easy", "dataset": "d", "question": "b",
             "correct": False, "unmeasured": False},
            {"id": "q3", "difficulty": "ambiguous", "dataset": "d", "question": "c",
             "correct": False, "unmeasured": True},
        ],
    }
    path = E.EVAL_DIR / "run_zz-resume-test.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    try:
        carried = E.load_measured("zz-resume-test")
        check("the measured questions are carried forward",
              sorted(carried) == ["q1", "q2"], str(sorted(carried)))
        check("the question the API refused is NOT carried forward",
              "q3" not in carried,
              "it must be asked again, it has no evidence behind it")
        check("a wrong-but-measured answer is kept, not re-asked",
              "q2" in carried and carried["q2"]["correct"] is False)

        rebuilt = E.QuestionResult(**carried["q1"])
        check("a carried row rebuilds into a real result",
              rebuilt.id == "q1" and rebuilt.correct and not rebuilt.unmeasured)
    finally:
        path.unlink(missing_ok=True)

    check("an unknown label resumes nothing rather than failing",
          E.load_measured("no-such-label-exists") == {})


# ---------------------------------------------------------------------------
# 3. Re-scoring a saved run
# ---------------------------------------------------------------------------

def test_rescore_rebuilds_stats_faithfully() -> None:
    """
    rescore --write must leave a run it did not change bit-for-bit the same.

    It rebuilds the stats block from the rows instead of patching the one or
    two fields that moved, because a block where accuracy has been updated
    and answer_accuracy has not is worse than either number alone. The way
    to prove the rebuild matches evaluate.py is to rebuild a run evaluate.py
    wrote and compare every field.
    """
    print("\n3. Re-scoring rebuilds every stat, not just the ones that moved")

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
    from rescore import recompute_stats                      # noqa: PLC0415

    runs = sorted((Path(__file__).resolve().parent.parent / "eval").glob("run_*.json"))
    check("there are saved runs to check against", bool(runs))

    for path in runs:
        run = json.loads(path.read_text(encoding="utf-8"))
        rebuilt = recompute_stats(run["results"], run["stats"])
        fields = ["total", "measured", "unmeasured", "correct", "accuracy",
                  "execution_accuracy", "answer_accuracy", "refusal_accuracy",
                  "clarified_when_asked_to", "refused_instead_of_clarifying",
                  "guessed_at_an_ambiguous_question"]
        wrong = {f: (run["stats"].get(f), rebuilt.get(f))
                 for f in fields
                 if f in run["stats"] and run["stats"][f] != rebuilt[f]}
        check(f"{path.stem}: rebuilt stats match the saved ones", not wrong, str(wrong))

    # And the timing fields, which scoring cannot change, are carried over.
    run = json.loads(runs[0].read_text(encoding="utf-8"))
    rebuilt = recompute_stats(run["results"], run["stats"])
    for field in ("avg_seconds", "avg_llm_turns", "total_self_corrections"):
        if field in run["stats"]:
            check(f"{field} is carried over untouched",
                  rebuilt[field] == run["stats"][field])


# ---------------------------------------------------------------------------
# 4. "None measured" must not be reported as "none correct"
# ---------------------------------------------------------------------------

def test_nothing_measured_is_not_zero_percent() -> None:
    """
    A score over an empty set is n/a, not 0%.

    A real run lost all three unanswerable questions to the daily token cap
    and still printed "refusals correct 0.0%", which reads as the agent
    failing every refusal it was given when it was given none. 0.0 and "not
    asked" are opposite claims and must not share a representation.
    """
    print("\n4. A score over nothing measured reads as n/a, not 0%")

    summary = E.RunSummary(label="t", model="m", value_hints=True, when="now")
    # Two answerable questions measured, both right; the unanswerable one lost.
    summary.results.append(E.QuestionResult(
        id="a1", difficulty="easy", dataset="sales", question="q",
        expected_behaviour="answer", correct=True))
    summary.results.append(E.QuestionResult(
        id="a2", difficulty="easy", dataset="sales", question="q",
        expected_behaviour="answer", correct=True))
    summary.results.append(E.QuestionResult(
        id="u1", difficulty="unanswerable", dataset="sales", question="q",
        expected_behaviour="refuse", expected_refusal=True,
        correct=False, unmeasured=True))

    stats = summary.stats()
    check("overall accuracy counts only what was measured", stats["accuracy"] == 100.0,
          str(stats["accuracy"]))
    check("refusal accuracy is None, not 0.0", stats["refusal_accuracy"] is None,
          str(stats["refusal_accuracy"]))
    check("the lost question is counted as unmeasured", stats["unmeasured"] == 1)
    check("and is not counted as wrong", stats["correct"] == 2)

    # The same distinction must survive a rebuild by rescore.py.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
    from rescore import recompute_stats                      # noqa: PLC0415
    rows = [{"id": "a1", "correct": True, "unmeasured": False, "expected_refusal": False,
             "execution_match": True, "answer_match": True, "expected_behaviour": "answer"},
            {"id": "u1", "correct": False, "unmeasured": True, "expected_refusal": True,
             "execution_match": False, "answer_match": False, "expected_behaviour": "refuse"}]
    rebuilt = recompute_stats(rows, {})
    check("rescore agrees: refusal accuracy is None",
          rebuilt["refusal_accuracy"] is None, str(rebuilt["refusal_accuracy"]))
    check("rescore agrees: overall is over the measured rows only",
          rebuilt["accuracy"] == 100.0, str(rebuilt["accuracy"]))


def test_running_out_of_steps_is_a_failure_not_a_lost_question() -> None:
    """
    The agent wraps BOTH an API failure and its own step cap in the same
    sentence ("could not write the summary: ..."). Treating the step cap as an
    API loss drops a real reasoning failure out of the denominator and raises
    the score -- the dangerous direction. One run really was reported as 20/29
    instead of 20/30 for exactly this reason.
    """
    print("\n-- running out of steps is the agent's failure, not the API's --")

    api = ("I ran the query below and got a result, but could not write the "
           "summary: Groq's per-minute rate limit was hit. Wait about a minute "
           "and ask again. The SQL and the result table are shown underneath.")
    steps = ("I ran the query below and got a result, but could not write the "
             "summary: I could not work this out within 6 steps. Try asking in "
             "a simpler way, or splitting it into two questions. The SQL and "
             "the result table are shown underneath.")

    check("a rate limit is still infrastructure", E.hit_infrastructure_limit(api))
    check("the day limit is still infrastructure",
          E.hit_infrastructure_limit(
              "Groq's free-tier limit for today is used up (200,000 tokens per day)."))
    check("a timeout is still infrastructure",
          E.hit_infrastructure_limit("the request timed out"))
    check("running out of steps is NOT infrastructure",
          not E.hit_infrastructure_limit(steps), steps[:60])
    check("the bare step-cap message is NOT infrastructure",
          not E.hit_infrastructure_limit(
              "I could not work this out within 6 steps."))
    check("an ordinary answer is not infrastructure",
          not E.hit_infrastructure_limit("The South region fell the most."))


def test_rescore_recovers_api_losses_from_older_runs() -> None:
    """
    Runs saved before the harness had an `unmeasured` field record an API
    failure only in the answer text. Re-scoring one must not count that as a
    wrong answer -- and must not then stamp "0 unmeasured" on the file, which
    would make a run that lost a third of its questions look complete.
    """
    print("\n-- re-scoring an older run recovers its API losses --")

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
    from rescore import recompute_stats                      # noqa: PLC0415

    rows = [
        {"id": "a1", "correct": True, "expected_refusal": False,
         "execution_match": True, "answer_match": True,
         "expected_behaviour": "answer", "agent_answer": "The answer is 42."},
        {"id": "a2", "correct": False, "expected_refusal": False,
         "execution_match": False, "answer_match": False,
         "expected_behaviour": "answer",
         "agent_answer": "Groq's rate limit was hit. Wait a few seconds and ask again."},
    ]
    # What rescore.rescore() does to a row before scoring it.
    for row in rows:
        if "unmeasured" not in row and E.hit_infrastructure_limit(
                row.get("agent_answer", "")):
            row["unmeasured"] = True

    check("the lost row is recovered as unmeasured", rows[1]["unmeasured"] is True)
    check("the answered row is left alone", "unmeasured" not in rows[0]
          or rows[0]["unmeasured"] is False)

    stats = recompute_stats(rows, {})
    check("it is not counted as wrong", stats["unmeasured"] == 1, str(stats))
    check("accuracy is over the one measured question", stats["accuracy"] == 100.0,
          str(stats["accuracy"]))
    check("and the file cannot claim it was complete", stats["measured"] == 1,
          str(stats["measured"]))


def main() -> int:
    print("=" * 74)
    print("DataPilot evaluation-harness tests")
    print("=" * 74)
    test_infrastructure_failures_are_not_scored()
    test_resume_retries_only_what_was_lost()
    test_rescore_rebuilds_stats_faithfully()
    test_nothing_measured_is_not_zero_percent()
    test_running_out_of_steps_is_a_failure_not_a_lost_question()
    test_rescore_recovers_api_losses_from_older_runs()
    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
