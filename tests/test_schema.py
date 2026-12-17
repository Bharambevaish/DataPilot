"""
Tests for the schema description and the find_values tool.

    python tests/test_schema.py

No API key needed. These cover the two pieces of machinery that exist purely
to stop the agent being misled by the data itself:

  * detect_cumulative_columns -- spotting running totals, so the agent is told
    not to SUM them across dates
  * find_values -- showing how a name is really spelled, so a zero-row result
    does not get mistaken for "there is no data"

Both are checked for FALSE POSITIVES as carefully as for true ones. A wrong
"cumulative" label would push the agent away from a correct SUM, and a
find_values hit on the wrong country is worse than no hit at all.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd                                      # noqa: E402

from src.data_loader import load_sample_dataset          # noqa: E402
from src.schema import (build_schema_text,               # noqa: E402
                        detect_cumulative_columns)
from src.tools import ToolBox                            # noqa: E402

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
# 1. Running totals
# ---------------------------------------------------------------------------

def test_cumulative_on_real_data() -> None:
    print("\n1. Running totals are spotted in real data, and only there")

    store = load_sample_dataset("covid_daily")
    try:
        frame = list(store.tables.values())[0].frame
        found = set(detect_cumulative_columns(frame))
        check("the three cumulative count columns are found",
              {"confirmed", "deaths", "recovered"} <= found, str(found))
        check("latitude is NOT called cumulative", "latitude" not in found, str(found))
        check("longitude is NOT called cumulative", "longitude" not in found, str(found))
    finally:
        store.cleanup()

    # Nothing in these is a running total; a false positive would steer the
    # agent away from a perfectly correct SUM.
    for name in ("sales", "shop_orders", "complaints"):
        store = load_sample_dataset(name)
        try:
            for table in store.tables.values():
                found = detect_cumulative_columns(table.frame)
                check(f"{name}/{table.name}: nothing wrongly flagged",
                      found == [], str(found))
        finally:
            store.cleanup()


def test_cumulative_on_made_up_data() -> None:
    print("\n2. Running totals are spotted in a clean made-up case")

    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    rows = []
    for site in ("A", "B", "C", "D"):
        running = 0
        for index, day in enumerate(dates):
            running += 10 + index                 # only ever climbs
            rows.append({"site": site, "read_date": day,
                         "total_kwh": running,    # cumulative
                         "daily_kwh": 10 + index, # a per-row figure
                         "temperature": 20 - index})   # falls
    frame = pd.DataFrame(rows)

    found = set(detect_cumulative_columns(frame))
    check("the running total is found", "total_kwh" in found, str(found))
    check("a falling column is not flagged", "temperature" not in found, str(found))

    # A column that bounces around must never be flagged.
    import numpy as np
    rng = np.random.default_rng(0)
    frame["noisy"] = rng.integers(0, 100, len(frame))
    check("a random column is not flagged",
          "noisy" not in detect_cumulative_columns(frame))

    # With no date column there is no sequence to judge, so nothing is flagged.
    no_dates = frame.drop(columns=["read_date"])
    check("no date column means no claim is made",
          detect_cumulative_columns(no_dates) == [])


def test_warning_reaches_the_prompt() -> None:
    print("\n3. The warning actually reaches the text the model reads")

    store = load_sample_dataset("covid_daily")
    try:
        text = build_schema_text(store)
        check("the column is marked inline",
              "CUMULATIVE RUNNING TOTAL" in text)
        check("there is an explicit warning line",
              "WARNING:" in text and "running totals" in text)
        check("it says not to sum across dates",
              "far too large" in text or "Do NOT SUM" in text)
    finally:
        store.cleanup()

    store = load_sample_dataset("sales")
    try:
        check("a table with no running totals gets no warning",
              "CUMULATIVE" not in build_schema_text(store))
    finally:
        store.cleanup()


# ---------------------------------------------------------------------------
# 4. find_values
# ---------------------------------------------------------------------------

def test_find_values() -> None:
    print("\n4. find_values finds real spellings and resists false ones")

    store = load_sample_dataset("covid_daily")
    toolbox = ToolBox.for_store(store)
    try:
        def look_up(term: str) -> str:
            record = toolbox.call("find_values", {
                "table_name": "covid_daily_reports",
                "column_name": "country_region",
                "search_text": term,
            })
            check(f"find_values('{term}') succeeded", record.ok, record.observation[:80])
            return record.observation

        # The case that caused a real failure: one country, two spellings.
        iran = look_up("Iran")
        check("Iran finds the parenthesised spelling too",
              "Iran (Islamic Republic of)" in iran, iran[:120])
        check("Iran does NOT drag in Iraq", "Iraq" not in iran, iran[:160])

        # Word order must not defeat it.
        korea = look_up("South Korea")
        check("South Korea reaches 'Korea, South'", "Korea, South" in korea, korea[:200])
        check("South Korea reaches 'Republic of Korea'",
              "Republic of Korea" in korea, korea[:200])

        china = look_up("China")
        check("China finds 'Mainland China'", "Mainland China" in china, china[:120])

        # A name that genuinely is not there must say so, not guess.
        missing = look_up("Atlantis")
        check("an absent name reports nothing resembling it",
              "No value" in missing, missing[:120])

        # Row counts are included, so the agent can judge which to use.
        check("counts are shown", "rows)" in china, china[:120])

        # Bad arguments explain themselves instead of raising.
        bad = toolbox.call("find_values", {"table_name": "covid_daily_reports",
                                           "column_name": "nope", "search_text": "x"})
        check("an unknown column is reported clearly",
              not bad.ok and "no column" in bad.observation.lower(),
              bad.observation[:90])
    finally:
        toolbox.close()
        store.cleanup()


def main() -> int:
    print("=" * 74)
    print("DataPilot schema and find_values tests")
    print("=" * 74)
    test_cumulative_on_real_data()
    test_cumulative_on_made_up_data()
    test_warning_reaches_the_prompt()
    test_find_values()
    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
