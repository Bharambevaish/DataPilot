"""
Tests for the chart picker.

    python tests/test_charts.py

No API key needed.

The rule these protect is simple: a chart exists to let you compare things.
A result with one row draws exactly one bar, one point or one slice, which
compares nothing -- it is just a coloured rectangle next to a number the
table already shows more precisely.

This was a real defect, visible on the deployed app: the question "which
region's sales dropped the most last quarter?" returns one row (South,
3199509.23) and the app drew a single giant bar labelled "South", captioned
"Comparing 'drop_amount' across 1 categories, so a bar chart."

The guard only covered a result that was one row AND one column, so a
one-row, two-column result slipped past it.

Both directions are checked. Refusing to chart a one-row result is only
correct if normal results still get their charts, so the "still draws"
tests matter as much as the "draws nothing" ones.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd                                      # noqa: E402

from src.charts import build_chart, suggest_chart        # noqa: E402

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
# One row: nothing to compare
# ---------------------------------------------------------------------------

def test_one_row_draws_nothing() -> None:
    print("\nA one-row result is a number, not a picture")

    # The exact result from the deployed app.
    screenshot = pd.DataFrame({"region": ["South"], "drop_amount": [3199509.2255]})
    spec = suggest_chart(screenshot)
    check("the live one-bar case now draws nothing",
          spec.chart_type == "none", f"got {spec.chart_type}")
    check("and says why in plain words",
          "nothing to compare" in spec.reason, spec.reason)

    single = pd.DataFrame({"total_orders": [4974]})
    check("a single number still has its own clearer message",
          suggest_chart(single).reason.startswith("The answer is a single number"),
          suggest_chart(single).reason)

    wide = pd.DataFrame({"region": ["South"], "quarter": ["Q4"], "revenue": [5116411.84]})
    check("one row stays uncharted however many columns it has",
          suggest_chart(wide).chart_type == "none")

    # build_chart must agree, including when the agent explicitly asked for
    # a bar chart -- an explicit request is only honoured if the shape of
    # the data supports a chart at all.
    figure, used = build_chart(screenshot, chart_type="bar")
    check("an explicit bar request on one row is refused too",
          figure is None and used.chart_type == "none", f"got {used.chart_type}")

    figure, used = build_chart(screenshot, chart_type="pie")
    check("and so is a pie request on one row",
          figure is None and used.chart_type == "none", f"got {used.chart_type}")


# ---------------------------------------------------------------------------
# The other direction: real results must still get their charts
# ---------------------------------------------------------------------------

def test_normal_results_still_chart() -> None:
    print("\nResults with something to compare still get a chart")

    two = pd.DataFrame({"region": ["North", "South"], "revenue": [10.0, 8.0]})
    check("two categories is still a bar chart",
          suggest_chart(two).chart_type == "bar")

    four = pd.DataFrame({"region": list("ABCD"), "revenue": [4.0, 3.0, 2.0, 1.0]})
    spec = suggest_chart(four)
    check("four categories is still a bar chart", spec.chart_type == "bar")
    check("and the reason counts them correctly",
          "across 4 categories" in spec.reason, spec.reason)

    # Two rows sharing one category still draw two bars, so this must survive.
    grouped = pd.DataFrame({"region": ["A", "A"], "quarter": ["Q3", "Q4"],
                            "revenue": [9.0, 5.0]})
    spec = suggest_chart(grouped)
    check("one category split into two bars is still worth drawing",
          spec.chart_type == "bar", spec.reason)
    check("and the word 'category' is singular there",
          "1 category," in spec.reason, spec.reason)

    months = pd.DataFrame({"date": pd.to_datetime(["2024-01-01", "2024-02-01",
                                                   "2024-03-01"]),
                           "revenue": [1.0, 2.0, 3.0]})
    check("a time series is still a line", suggest_chart(months).chart_type == "line")

    figure, used = build_chart(four)
    check("and a normal result really does produce a figure",
          figure is not None and used.chart_type == "bar")


# ---------------------------------------------------------------------------
# The cases that were already handled, kept so they cannot regress
# ---------------------------------------------------------------------------

def test_empty_and_unchartable() -> None:
    print("\nEmpty and unchartable results")

    empty = pd.DataFrame({"region": [], "revenue": []})
    check("an empty result draws nothing",
          suggest_chart(empty).chart_type == "none")

    words = pd.DataFrame({"region": ["North", "South"], "manager": ["Asha", "Ravi"]})
    check("nothing numeric means nothing to measure",
          suggest_chart(words).chart_type == "none")

    pair = pd.DataFrame({"unit_price": [10.0, 20.0, 30.0],
                         "quantity": [3.0, 2.0, 1.0]})
    check("two numeric columns is a scatter",
          suggest_chart(pair).chart_type == "scatter")


def main() -> int:
    print("=" * 74)
    print("DataPilot chart tests")
    print("=" * 74)
    test_one_row_draws_nothing()
    test_normal_results_still_chart()
    test_empty_and_unchartable()
    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
