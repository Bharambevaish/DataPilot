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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluate import answer_states_gold                 # noqa: E402
from src.data_loader import load_sample_dataset         # noqa: E402
from src.executor import Executor                       # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
QUESTION_FILES = ["questions.json", "questions_hard.json", "questions_heldout.json"]


def load_all_questions() -> dict[str, dict]:
    """Every question from every set, keyed by id."""
    out: dict[str, dict] = {}
    for name in QUESTION_FILES:
        path = EVAL_DIR / name
        if path.exists():
            for question in json.loads(path.read_text(encoding="utf-8"))["questions"]:
                out[question["id"]] = question
    return out


def rescore(run_path: Path, questions: dict[str, dict]) -> None:
    run = json.loads(run_path.read_text(encoding="utf-8"))
    results = run["results"]

    datasets = sorted({r["dataset"] for r in results})
    stores = {name: load_sample_dataset(name) for name in datasets}
    executors = {name: Executor(stores[name], max_rows=1000) for name in datasets}

    changed: list[str] = []
    old_correct = sum(1 for r in results if r["correct"])
    new_correct = 0

    try:
        for r in results:
            question = questions.get(r["id"])
            # Refusal and clarification questions do not use answer_states_gold.
            if question is None or not question.get("gold_sql"):
                new_correct += bool(r["correct"])
                continue

            gold = executors[r["dataset"]].run(question["gold_sql"]).dataframe
            now_answer = answer_states_gold(gold, r.get("agent_answer", ""))
            now_correct = bool(r.get("execution_match")) or now_answer
            new_correct += now_correct

            if now_answer != bool(r.get("answer_match")) or now_correct != bool(r["correct"]):
                changed.append(
                    f"    {r['id']:5} answer_match {r.get('answer_match')} -> {now_answer}"
                    f"   correct {r['correct']} -> {now_correct}"
                )
    finally:
        for executor in executors.values():
            executor.close()
        for store in stores.values():
            store.cleanup()

    total = len(results)
    print(f"\n{run['label']}  ({total} questions)")
    print(f"  accuracy: {round(100.0 * old_correct / total, 1)}%  ->  "
          f"{round(100.0 * new_correct / total, 1)}%   "
          f"({old_correct}/{total} -> {new_correct}/{total})")
    if changed:
        print("  questions whose score moved:")
        print("\n".join(changed))
    else:
        print("  no question changed verdict")


def main() -> int:
    wanted = sys.argv[1:]
    paths = ([EVAL_DIR / f"run_{label}.json" for label in wanted]
             if wanted else sorted(EVAL_DIR.glob("run_*.json")))
    questions = load_all_questions()

    for path in paths:
        if not path.exists():
            print(f"(skipping {path.name}: not found)")
            continue
        rescore(path, questions)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
