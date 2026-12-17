"""
Re-score saved evaluation runs after a change to the scoring code.

    python eval/rescore.py                       # every run_*.json
    python eval/rescore.py hard-baseline

Why this exists: twice now a question has been scored wrong because of a bug
in the scorer rather than a mistake by the agent. When the scorer is fixed,
the old runs have to be re-scored, or the before/after comparison is really
comparing two different rulers.

What it can and cannot recompute. The run files store the agent's ANSWER
TEXT, so `answer_match` can be recalculated exactly. They do not store the
agent's result DataFrame, so `execution_match` cannot be, and the saved value
is reused. Since a question counts as correct when either check passes, the
overall verdict is still exact:

    correct = saved execution_match  OR  recomputed answer_match

Nothing is written back. This only reports what would change.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluate import answer_states_gold, hit_infrastructure_limit  # noqa: E402
from src.data_loader import load_sample_dataset         # noqa: E402
from src.executor import Executor                       # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
QUESTION_FILES = ["questions.json", "questions_hard.json", "questions_heldout.json",
                  "questions_heldout2.json"]


def load_all_questions() -> dict[str, dict]:
    """Every question from every set, keyed by id."""
    out: dict[str, dict] = {}
    for name in QUESTION_FILES:
        path = EVAL_DIR / name
        if path.exists():
            for question in json.loads(path.read_text(encoding="utf-8"))["questions"]:
                out[question["id"]] = question
    return out


def recompute_stats(results: list[dict], old: dict) -> dict:
    """
    Rebuild the stats block from the per-question rows.

    Every number evaluate.py reports is derivable from the rows, so this
    mirrors its definitions rather than patching a few fields and leaving the
    rest stale -- a half-updated stats block is how a run starts lying.
    Timing and turn counts are properties of the run, not of the scoring, so
    they are carried over unchanged.
    """
    measured = [r for r in results if not r.get("unmeasured")]
    answerable = [r for r in measured if not r.get("expected_refusal")]
    unanswerable = [r for r in measured if r.get("expected_refusal")]

    def accuracy(rows: list[dict]) -> float | None:
        # None, not 0.0, when nothing was measured -- see Summary.accuracy in
        # evaluate.py. "0% of nothing" reads as total failure.
        if not rows:
            return None
        return round(100.0 * sum(1 for r in rows if r["correct"]) / len(rows), 1)

    stats = dict(old)
    stats.update({
        "total": len(results),
        "measured": len(measured),
        "unmeasured": len(results) - len(measured),
        "correct": sum(1 for r in measured if r["correct"]),
        "accuracy": accuracy(measured),
        "execution_accuracy": round(
            100.0 * sum(1 for r in answerable if r.get("execution_match"))
            / max(len(answerable), 1), 1),
        "answer_accuracy": round(
            100.0 * sum(1 for r in answerable if r.get("answer_match"))
            / max(len(answerable), 1), 1),
        "refusal_accuracy": accuracy(unanswerable),
        "clarified_when_asked_to": sum(
            1 for r in results
            if r.get("expected_behaviour") == "clarify" and r.get("asked_for_clarification")),
        "refused_instead_of_clarifying": sum(
            1 for r in results
            if r.get("expected_behaviour") == "clarify"
            and r.get("refused") and not r.get("asked_for_clarification")),
        "guessed_at_an_ambiguous_question": sum(
            1 for r in results
            if r.get("expected_behaviour") == "clarify" and not r["correct"]),
    })
    return stats


def _reason_for(row: dict, correct: bool) -> str | None:
    """
    The one-line reason, rebuilt to match a re-scored verdict.

    Mirrors the tail of evaluate.evaluate_one. It cannot say "no result table
    was produced", because the run files do not store the table -- only its row
    count -- so that case falls through to the row-count comparison.
    """
    gold_rows, agent_rows = row.get("gold_rows"), row.get("agent_rows")
    if not correct:
        if agent_rows != gold_rows:
            return (f"wrong values and wrong shape "
                    f"(gold {gold_rows} rows, agent {agent_rows})")
        return "same shape, different numbers"
    if not row.get("execution_match"):
        return (f"answer correct, table shaped differently from gold "
                f"(gold {gold_rows} rows, agent {agent_rows})")
    return None


def rescore(run_path: Path, questions: dict[str, dict], write: bool = False) -> None:
    run = json.loads(run_path.read_text(encoding="utf-8"))
    results = run["results"]

    datasets = sorted({r["dataset"] for r in results})
    stores = {name: load_sample_dataset(name) for name in datasets}
    executors = {name: Executor(stores[name], max_rows=1000) for name in datasets}

    changed: list[str] = []
    unknown: list[str] = []
    old_correct = sum(1 for r in results
                      if r["correct"] and not r.get("unmeasured"))
    new_correct = 0

    try:
        for r in results:
            # Runs saved before the harness had an `unmeasured` flag record an
            # API failure only in the answer text, so a re-score of those files
            # would otherwise count 'Groq's rate limit was hit' as a wrong
            # answer -- and then stamp "30 measured, 0 unmeasured" on top,
            # making a run that lost a third of its questions look complete.
            # Recover the flag from the text the agent actually wrote.
            if "unmeasured" not in r and hit_infrastructure_limit(r.get("agent_answer", "")):
                r["unmeasured"] = True
                r["failure_reason"] = (
                    "NOT MEASURED: the model API rate-limited or timed out, so the "
                    "agent never got to answer")

            question = questions.get(r["id"])
            if r.get("unmeasured"):
                # Not a score at all. It is carried as-is and left out of both
                # the numerator and the denominator.
                r["correct"] = False
                continue
            if question is None:
                # Its question set is not in QUESTION_FILES, so this row was
                # NOT re-scored and its old verdict was kept. Silence here
                # once produced a confident "nothing changed" over a whole run
                # that had not been checked at all, so it is now reported.
                unknown.append(r["id"])
                new_correct += bool(r["correct"])
                continue
            # Refusal and clarification questions do not use answer_states_gold.
            if not question.get("gold_sql"):
                new_correct += bool(r["correct"])
                continue

            gold = executors[r["dataset"]].run(question["gold_sql"]).dataframe
            now_answer = answer_states_gold(gold, r.get("agent_answer", ""))
            now_correct = bool(r.get("execution_match")) or now_answer
            new_correct += now_correct

            if now_answer != bool(r.get("answer_match")) or now_correct != bool(r["correct"]):
                changed.append(
                    f"    {r['id']:5} answer_match {r.get('answer_match')} -> {now_answer}"
                    f"   correct {r['correct']} -> {now_correct}")
                # The stored reason was written for the OLD verdict, so a row
                # that has just flipped would otherwise keep a sentence that
                # contradicts its own score -- a failure captioned "answer
                # correct". Rewrite it the way evaluate.py would.
                r["failure_reason"] = _reason_for(r, now_correct)
            r["answer_match"] = now_answer
            r["correct"] = now_correct
    finally:
        for executor in executors.values():
            executor.close()
        for store in stores.values():
            store.cleanup()

    total = len(results)
    # Divide by what was MEASURED, as evaluate.py does. Dividing by every row
    # counts questions the API refused as wrong answers, which is how this
    # project once reported two baselines ten points below the truth.
    measured = sum(1 for r in results if not r.get("unmeasured"))
    print(f"\n{run['label']}  ({total} questions"
          f"{f', {total - measured} not measured' if measured != total else ''})")
    print(f"  accuracy over the {measured} measured: "
          f"{round(100.0 * old_correct / max(measured, 1), 1)}%  ->  "
          f"{round(100.0 * new_correct / max(measured, 1), 1)}%   "
          f"({old_correct}/{measured} -> {new_correct}/{measured})")
    if changed:
        print("  questions whose score moved:")
        print("\n".join(changed))
    else:
        print("  no question changed verdict")
    if unknown:
        print(f"  NOT RE-SCORED -- no question file here defines "
              f"{len(unknown)} of these ids, so their old verdicts were kept: "
              f"{', '.join(unknown[:8])}{' ...' if len(unknown) > 8 else ''}")
        print("  Add their question set to QUESTION_FILES before trusting this run.")

    if write:
        if unknown:
            print("  NOT WRITTEN: fix QUESTION_FILES first, or the saved file "
                  "would mix re-scored rows with un-re-scored ones.")
            return
        run["stats"] = recompute_stats(results, run["stats"])
        run["rescored"] = {"when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "questions_moved": len(changed)}
        run_path.write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
        print(f"  written back to {run_path.name} "
              f"(accuracy now {run['stats']['accuracy']}%)")


def main() -> int:
    arguments = sys.argv[1:]
    write = "--write" in arguments
    wanted = [a for a in arguments if not a.startswith("--")]
    paths = ([EVAL_DIR / f"run_{label}.json" for label in wanted]
             if wanted else sorted(EVAL_DIR.glob("run_*.json")))
    questions = load_all_questions()

    for path in paths:
        if not path.exists():
            print(f"(skipping {path.name}: not found)")
            continue
        rescore(path, questions, write=write)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
