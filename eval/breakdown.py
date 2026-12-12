"""
Print a by-category breakdown of saved evaluation runs.

    python eval/breakdown.py heldout2-after
    python eval/breakdown.py v1-baseline easy-after

compare_runs.py prints the headline numbers; this prints the per-category
table that goes into the results files, plus every failure with its reason.
It reads eval/run_<label>.json, so the tables in the reports are copied from
the saved runs rather than typed out by hand.

Questions the API refused to answer (unmeasured) are counted separately and
excluded from the accuracy, because an infrastructure failure is not a
reasoning failure. A category lost entirely to the API is left OUT of the
table rather than shown as 0%, which would read as the agent failing at it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
ORDER = ["messy_values", "typo", "multi_step", "ambiguous", "impossible"]


def load(label: str) -> dict:
    path = EVAL_DIR / f"run_{label}.json"
    if not path.exists():
        raise SystemExit(f"No such run: {path}")
    return json.loads(path.read_text())


def by_category(run: dict) -> dict[str, dict]:
    buckets: dict[str, dict] = {}
    for row in run["results"]:
        bucket = buckets.setdefault(row["difficulty"],
                                    {"n": 0, "correct": 0, "unmeasured": 0, "fails": []})
        if row.get("unmeasured"):
            bucket["unmeasured"] += 1
            continue
        bucket["n"] += 1
        if row["correct"]:
            bucket["correct"] += 1
        else:
            bucket["fails"].append(row)
    return buckets


def main() -> int:
    labels = sys.argv[1:]
    if not labels:
        raise SystemExit("Give one or more run labels, e.g. heldout2-after")

    for label in labels:
        run = load(label)
        stats = run["stats"]
        buckets = by_category(run)
        print(f"\n{'=' * 74}\n{label}   {run['when'][:16]}   model {run['model']}\n{'=' * 74}")
        measured = stats.get("measured", stats["total"])
        print(f"overall: {stats['correct']}/{measured} measured = "
              f"{stats['accuracy']}%   (attempted {stats['total']}, "
              f"lost to the API {stats.get('unmeasured', 0)})")

        print(f"\n| Category | Correct | Measured | Accuracy |")
        print(f"|---|---|---|---|")
        for name in ORDER + [k for k in buckets if k not in ORDER]:
            bucket = buckets.get(name)
            if not bucket or bucket["n"] == 0:
                continue          # never asked, or lost entirely to the API
            pct = 100.0 * bucket["correct"] / bucket["n"]
            print(f"| {name} | {bucket['correct']} | {bucket['n']} | {pct:.1f}% |")

        fails = [r for bucket in buckets.values() for r in bucket["fails"]]
        if fails:
            print(f"\nfailures ({len(fails)}):")
            for row in sorted(fails, key=lambda r: ORDER.index(r["difficulty"])
                              if r["difficulty"] in ORDER else 99):
                print(f"  {row['id']:5s} {row['difficulty']:13s} {row['question']}")
                print(f"        reason: {row.get('failure_reason') or '(none recorded)'}")
        lost = [r for r in run["results"] if r.get("unmeasured")]
        if lost:
            print(f"\nnot measured -- the API refused these ({len(lost)}):")
            for row in lost:
                print(f"  {row['id']:5s} {row['difficulty']:13s} {row['question']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
