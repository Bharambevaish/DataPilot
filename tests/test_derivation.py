"""
Tests that the SQL shown to the user actually computes the answer.

    python tests/test_derivation.py

No API key needed. These cover the check that stops two ways of producing a
right-looking number from a query nobody can re-run:

  * a query that reads no table, so it is arithmetic on numbers typed into it
  * a query carrying a figure copied out of an earlier result

The real case this comes from: asked what share of cases were in the three
worst-affected countries, the agent ran two queries, then submitted

    SELECT (146752.0 / 304061.0) * 100

It answered 48.3% where the truth was 52.75%, and the SQL displayed beside the
answer could not be re-run against changed data. The printed answer looked
plausible, which is exactly why this needs a test and not an eyeball.

False positives matter as much as true ones: a threshold like 1000, a year
like 2020, or a percentage multiplier like 100.0 must all stay allowed.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd                                      # noqa: E402

from src.executor import QueryResult                     # noqa: E402
from src.tools import (MIN_DIGITS_TO_LOOK_COPIED,        # noqa: E402
                       ToolBox, _significant_digits,
                       derivation_problem)
from src.agent import (CLARIFY_PHRASE, REFUSAL_PHRASE,   # noqa: E402
                       SYSTEM_PROMPT)
from src.data_loader import load_sample_dataset          # noqa: E402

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


def result_of(**columns) -> QueryResult:
    """A stand-in for a query that already ran and returned these numbers."""
    return QueryResult(dataframe=pd.DataFrame(columns), sql="x",
                       requested_sql="x", duration_seconds=0.0)


# ---------------------------------------------------------------------------
# 1. Counting the digits that matter
# ---------------------------------------------------------------------------

def test_significant_digits() -> None:
    print("\n1. A measured figure is told apart from a round threshold")
    for text, expected in (("146752", 6), ("146752.0", 6), ("304061", 6),
                           ("1000", 1), ("2020", 3), ("100.0", 1),
                           ("0", 0), ("52.75", 4), ("1", 1)):
        got = _significant_digits(text)
        check(f"{text!r} -> {expected} significant digit(s)", got == expected, f"got {got}")
    check("the threshold sits above a round 1000 and a year",
          _significant_digits("1000") < MIN_DIGITS_TO_LOOK_COPIED
          and _significant_digits("2020") < MIN_DIGITS_TO_LOOK_COPIED)
    check("and at or below a real measurement",
          _significant_digits("146752") >= MIN_DIGITS_TO_LOOK_COPIED)


# ---------------------------------------------------------------------------
# 2. A query that reads no table
# ---------------------------------------------------------------------------

def test_query_without_a_table() -> None:
    print("\n2. Arithmetic on typed-in numbers is refused")

    problem = derivation_problem("SELECT (146752.0 / 304061.0) * 100 AS pct", [])
    check("the real ms5 query is refused", problem is not None)
    check("the reason says it reads no table",
          problem is not None and "no table" in problem.lower(), str(problem))
    check("the reason tells the agent what to do instead",
          problem is not None and "with" in problem.lower(), str(problem))

    check("a bare SELECT of a constant is refused too",
          derivation_problem("SELECT 42 AS answer", []) is not None)
    check("a genuine query over a table is allowed",
          derivation_problem(
              "SELECT COUNT(*) AS n FROM covid_daily_reports", []) is None)
    # Unparseable SQL is the guard's job, not ours -- we must not mask it.
    check("SQL we cannot parse is passed through untouched",
          derivation_problem("SELEKT nonsense FROM", []) is None)


# ---------------------------------------------------------------------------
# 3. A figure copied out of an earlier result
# ---------------------------------------------------------------------------

def test_copied_figures() -> None:
    print("\n3. A number lifted from an earlier result is refused")

    earlier = [result_of(top3=[146752]), result_of(world=[304061])]

    problem = derivation_problem(
        "SELECT 146752.0 / 304061.0 * 100 AS pct FROM covid_daily_reports", earlier)
    check("a copied figure is caught even when a table is named",
          problem is not None)
    check("the reason names the offending number",
          problem is not None and "146752" in problem, str(problem))

    check("with no earlier results there is nothing to copy from",
          derivation_problem(
              "SELECT 146752.0 / 304061.0 AS pct FROM covid_daily_reports", []) is None)

    # --- the false positives that would make this unusable ----------------
    print("   (and the things that must stay allowed)")
    allowed = [
        ("a row-count threshold",
         "SELECT COUNT(*) FROM covid_daily_reports WHERE confirmed > 1000"),
        ("a year",
         "SELECT * FROM covid_daily_reports WHERE report_date >= '2020-01-01'"),
        ("a percentage multiplier",
         "SELECT 100.0 * COUNT(*) / 5 AS pct FROM covid_daily_reports"),
        ("a LIMIT",
         "SELECT country_region FROM covid_daily_reports LIMIT 1000"),
        ("the properly derived version",
         """WITH per_country AS (
                SELECT country_region, SUM(confirmed) AS c
                FROM covid_daily_reports GROUP BY country_region)
            SELECT 100.0 * (SELECT SUM(c) FROM (
                     SELECT c FROM per_country ORDER BY c DESC LIMIT 3))
                 / (SELECT SUM(c) FROM per_country) AS pct"""),
    ]
    for label, sql in allowed:
        check(f"{label} is allowed", derivation_problem(sql, earlier) is None,
              str(derivation_problem(sql, earlier)))

    # Filtering is not laundering. A figure only becomes a problem when the
    # query CALCULATES with it; using one to pick rows is ordinary two-step
    # work. Blocking that would make a drill-down impossible: ask which
    # establishment was worst, then ask about that establishment, and the id
    # the first query returned is exactly what the second must filter on.
    print("   (filtering on an earlier figure, which must stay allowed)")
    ids = [result_of(facility_id=[12395959], n=[7])]
    for label, sql in (
        ("a drill-down by id",
         "SELECT * FROM covid_daily_reports WHERE facility_id = 12395959"),
        ("an id in an IN list",
         "SELECT * FROM covid_daily_reports WHERE facility_id IN (12395959)"),
        ("a threshold that happens to equal an earlier figure",
         "SELECT COUNT(*) FROM covid_daily_reports WHERE confirmed > 146752"),
    ):
        check(f"{label} is allowed", derivation_problem(sql, ids + earlier) is None,
              str(derivation_problem(sql, ids + earlier)))

    # ... but calculating with that same id is still refused.
    check("arithmetic on a copied figure is still refused",
          derivation_problem(
              "SELECT 304061 - 146752 AS gap FROM covid_daily_reports",
              earlier) is not None)
    check("and so is a copied figure inside a percentage",
          derivation_problem(
              "SELECT 100.0 * 146752 / 304061 AS pct FROM covid_daily_reports",
              earlier) is not None)


# ---------------------------------------------------------------------------
# 4. The agent is made to fix it, not the user
# ---------------------------------------------------------------------------

def test_toolbox_sends_it_back() -> None:
    print("\n4. The refusal reaches the agent as a repairable error")

    store = load_sample_dataset("sales")
    try:
        box = ToolBox.for_store(store)
        try:
            first = box.call("run_sql", {
                "query": "SELECT SUM(quantity) AS total FROM sales"})
            check("a normal query succeeds", first.ok, first.observation[:90])
            total = float(box.last_result.dataframe.iloc[0, 0])
            check("it returned a number to copy", total > 0)

            before = box.failed_sql_attempts
            copied = box.call("run_sql", {
                "query": f"SELECT {total:.0f} / 2.0 AS half FROM sales"})
            check("copying that number back in is rejected", not copied.ok,
                  copied.observation[:120])
            check("it counts as a failed attempt the agent must fix",
                  box.failed_sql_attempts == before + 1)
            check("the last good result is not replaced by the rejected one",
                  box.last_result is not None
                  and float(box.last_result.dataframe.iloc[0, 0]) == total)

            no_table = box.call("run_sql", {"query": "SELECT 1.0 / 2.0 AS half"})
            check("a table-less query is rejected through the toolbox too",
                  not no_table.ok, no_table.observation[:120])
        finally:
            box.close()
    finally:
        store.cleanup()


# ---------------------------------------------------------------------------
# 5. The instruction the agent is given
# ---------------------------------------------------------------------------

def test_the_prompt_says_so() -> None:
    print("\n5. The agent is told to derive, not paste")

    # Checked as the model receives it, with line wrapping flattened, so that
    # re-wrapping a paragraph does not fail a test about its meaning. The
    # guard in tools.py catches this after the fact; the prompt is what stops
    # it happening, and a rule nothing tests is a rule that quietly goes away.
    prompt = " ".join(SYSTEM_PROMPT.format(schema="(schema here)",
                                          refusal_phrase=REFUSAL_PHRASE,
                                          clarify_phrase=CLARIFY_PHRASE).split())
    check("an earlier figure is named as a fact, not an input to SQL",
          "it is NOT a number to type into the next query" in prompt)
    check("arithmetic over two results must be one derived query",
          "write ONE query that reads the tables again and derives both parts"
          in prompt)
    check("a query with no FROM clause is ruled out",
          "never submit a query with no FROM clause" in prompt)
    check("the reason given is that the user is shown the query",
          "cannot be re-run or checked" in prompt)
    check("the agent is warned it will be handed back to rewrite",
          "handed back to you to rewrite" in prompt)
    check("a worked example is included", "Example F" in prompt)

    block = prompt[prompt.index("Example F"):]
    block = block[:block.index("=== ")] if "=== " in block else block
    check("the example shows the wrong query explicitly",
          "Wrong: SELECT (146752.0 / 304061.0) * 100" in block)
    check("and the derived version that replaces it", "WITH per_country AS" in block)
    # The wrong query in the example must actually be caught by the guard, or
    # the example is teaching something the code does not enforce.
    check("the example's wrong query is one the guard refuses",
          derivation_problem("SELECT (146752.0 / 304061.0) * 100", []) is not None)


def main() -> int:
    print("=" * 74)
    print("DataPilot SQL-derivation tests")
    print("=" * 74)
    test_significant_digits()
    test_query_without_a_table()
    test_copied_figures()
    test_toolbox_sends_it_back()
    test_the_prompt_says_so()
    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
