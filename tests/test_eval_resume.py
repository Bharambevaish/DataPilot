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


def main() -> int:
    print("=" * 74)
    print("DataPilot evaluation-harness tests")
    print("=" * 74)
    test_infrastructure_failures_are_not_scored()
    test_resume_retries_only_what_was_lost()
    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
