"""
The tools the agent is allowed to use.

This is the part that makes DataPilot an *agent* rather than a chatbot. A
chatbot answers from whatever is in its context. An agent is given a list of
tools, decides for itself which to call and with what arguments, sees the
result, and decides what to do next.

The LLM never touches the data. It can only ask for one of these four things:

    list_tables()                      -> which tables exist
    describe_table(table_name)         -> columns, types, example values
    run_sql(query)                     -> run a read-only query, see the rows
    make_chart(chart_type, x, y, title)-> ask for a chart of the last result

Every tool returns **text**, because text is all the model can read. run_sql
returns either a small markdown table or an error message -- and that error
message is the whole trick behind self-correction: a failed query comes back
as a readable explanation, so on its next turn the model can fix it.

ToolBox also remembers the last successful query result. That matters because
make_chart cannot hand a picture to the model; it records what chart was asked
for, and the UI draws it afterwards from the stored result.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from src.data_loader import DataStore
from src.executor import Executor, QueryError, QueryResult
from src.schema import describe_table
import pandas as pd
import sqlglot
from sqlglot import exp

from src.sql_guard import UnsafeSQLError

# How many result rows to show the model. Enough to reason about, small enough
# to leave room in the context window.
ROWS_SHOWN_TO_MODEL = 20

# How many candidate spellings find_values reports back.
VALUES_SHOWN_TO_MODEL = 15

# How alike two values must be to be worth showing. Tuned on real cases:
# "South Korea" must reach "Korea, South", while "Iran" must NOT drag in
# "Iraq" -- suggesting a different country is worse than suggesting nothing.
MATCH_THRESHOLD = 0.60

# Words that carry no identity and would otherwise create false matches.
_NOISE_WORDS = {"of", "the", "and", "a", "an"}


def _tokens(text: str) -> set[str]:
    """The meaningful words in a value, lower-cased and stripped of punctuation."""
    cleaned = re.sub(r"[^0-9a-z]+", " ", str(text).lower())
    return {w for w in cleaned.split() if w and w not in _NOISE_WORDS}


def _similarity(needle: str, needle_tokens: set[str], value: str) -> float:
    """
    How alike are a search term and a real value?

    Word-by-word first, characters only as a fallback. That ordering matters:
    "South Korea" and "Korea, South" are the same country but share barely any
    character sequence, so a purely character-based score misses the one case
    this tool most needs to catch. Meanwhile "Iran" and "Iraq" are 75%
    identical as characters and are different countries, so the character
    fallback is held to a high bar.
    """
    lowered = str(value).lower().strip()
    if lowered == needle:
        return 1.0
    if needle in lowered or lowered in needle:
        return 0.95                      # "Iran" inside "Iran (Islamic Republic of)"

    value_tokens = _tokens(value)
    shared = needle_tokens & value_tokens
    if shared:
        union = needle_tokens | value_tokens
        return 0.60 + 0.35 * (len(shared) / max(len(union), 1))

    # No word in common: only a very close spelling counts.
    ratio = SequenceMatcher(None, needle, lowered).ratio()
    return ratio if ratio >= 0.80 else 0.0


# ---------------------------------------------------------------------------
# The tool definitions, in the JSON-schema format the Groq API expects
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_tables",
            "description": (
                "List the tables available, with their row and column counts. "
                "Use this first if you are unsure what data exists."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_table",
            "description": (
                "Show one table in detail: every column with its type, the range "
                "of numbers and dates, the possible values of short text columns, "
                "and three example rows. Use this before writing SQL if you are "
                "not certain a column exists or what its values look like."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "The exact name of the table to describe.",
                    },
                },
                "required": ["table_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_values",
            "description": (
                "Look up how a name is actually spelled in a text column. Give a "
                "search term and get back the real values that resemble it, with "
                "how many rows each has. Use this BEFORE filtering a text column "
                "on a name, and ALWAYS when a query returns zero rows, because "
                "the same thing is often recorded under several spellings "
                "(for example 'UK' and 'United Kingdom' in the same column)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "The table to look in.",
                    },
                    "column_name": {
                        "type": "string",
                        "description": "The text column to search.",
                    },
                    "search_text": {
                        "type": "string",
                        "description": "The name or word you are looking for.",
                    },
                },
                "required": ["table_name", "column_name", "search_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (
                "Run one read-only SQL SELECT query (DuckDB syntax) and get the "
                "rows back. This is the only way to obtain real numbers. If the "
                "query fails you will be told exactly why, and you should fix the "
                "query and call this tool again."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "A single SELECT statement (it may start with WITH). "
                            "No semicolons separating several statements, and no "
                            "statement that changes data."
                        ),
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_chart",
            "description": (
                "Ask for a chart of the most recent query result. Call this only "
                "when a chart genuinely helps -- comparing categories, or showing "
                "a change over time. Do not chart a single number. The chart is "
                "shown to the user; you do not see it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "chart_type": {
                        "type": "string",
                        "enum": ["bar", "barh", "line", "area", "scatter"],
                        "description": (
                            "bar for comparing categories, barh when there are many "
                            "categories or long labels, line for change over time, "
                            "area for one series over time, scatter for two numbers."
                        ),
                    },
                    "x": {
                        "type": "string",
                        "description": "Column from the last result to use for the x-axis.",
                    },
                    "y": {
                        "type": "string",
                        "description": "Column from the last result to use for the y-axis.",
                    },
                    "title": {
                        "type": "string",
                        "description": "A short title describing what the chart shows.",
                    },
                },
                "required": ["chart_type"],
            },
        },
    },
]

TOOL_NAMES = [definition["function"]["name"] for definition in TOOL_DEFINITIONS]


# ---------------------------------------------------------------------------
# A record of each call, for the "How I got this" panel and the logs
# ---------------------------------------------------------------------------

@dataclass
class ToolCallRecord:
    """One tool call: what was asked, what came back, and whether it worked."""
    name: str
    arguments: dict[str, Any]
    ok: bool
    observation: str                  # the text handed back to the model
    error: str | None = None
    duration_seconds: float = 0.0

    def short_description(self) -> str:
        """A one-line summary for the UI."""
        if self.name == "run_sql":
            query = str(self.arguments.get("query", "")).strip().replace("\n", " ")
            return f"run_sql: {query[:90]}"
        if self.name == "describe_table":
            return f"describe_table: {self.arguments.get('table_name', '?')}"
        if self.name == "find_values":
            return (f"find_values: {self.arguments.get('column_name', '?')} "
                    f"~ '{self.arguments.get('search_text', '')}'")
        if self.name == "make_chart":
            return f"make_chart: {self.arguments.get('chart_type', '?')}"
        return self.name


@dataclass
class ChartRequest:
    """What the model asked make_chart for."""
    chart_type: str
    x: str | None = None
    y: str | None = None
    title: str = ""


# ---------------------------------------------------------------------------
# Making sure the SQL actually computes the answer
# ---------------------------------------------------------------------------

# How many significant digits a numeric literal needs before we treat it as a
# figure lifted from an earlier result rather than an ordinary threshold.
# "1000" has one, "2020" has three, "146752" has six.
MIN_DIGITS_TO_LOOK_COPIED = 4


def _significant_digits(text: str) -> int:
    """How many digits a numeric literal carries, ignoring padding zeros."""
    digits = text.strip().lstrip("+-").replace(".", "").lstrip("0").rstrip("0")
    return len(digits)


def _numbers_already_returned(results: list[QueryResult]) -> set[float]:
    """Every number any earlier query in this conversation returned."""
    seen: set[float] = set()
    for result in results:
        frame = result.dataframe
        if frame is None or frame.empty:
            continue
        for column in frame.columns:
            for value in frame[column].tolist():
                if value is None or isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)):
                    try:
                        if pd.isna(value):
                            continue
                    except (TypeError, ValueError):
                        pass
                    seen.add(float(value))
    return seen


# The arithmetic a copied figure gets laundered through. A figure used in a
# comparison is a different thing entirely: "WHERE facility_id = 12395959"
# is an ordinary drill-down into a row an earlier query just pointed at, and
# refusing those would make two-step questions impossible to answer.
CALCULATION_NODES = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod)


def _literals_being_calculated_with(statement: exp.Expression) -> list[exp.Literal]:
    """
    The numeric literals this query does arithmetic with.

    Only these can launder an earlier result into a new figure. A literal that
    merely filters or limits -- an id, a ZIP code, a score threshold, a LIMIT
    -- is left alone, however many digits it has.
    """
    found: list[exp.Literal] = []
    for calculation in statement.find_all(*CALCULATION_NODES):
        for literal in calculation.find_all(exp.Literal):
            if literal.is_number:
                found.append(literal)
    return found


def derivation_problem(query: str, earlier: list[QueryResult]) -> str | None:
    """
    Say why a query would not stand on its own, or None if it is fine.

    The figures a user is shown have to be reproducible from the SQL shown
    beside them. Two ways that breaks:

      * the query reads no table, so it is arithmetic on numbers typed into
        it -- "SELECT (146752.0 / 304061.0) * 100";
      * the query does arithmetic with a figure copied out of an earlier
        result, so it is right today and stale the moment the data changes.

    A figure used to FILTER is not this. Drilling into one row by an id an
    earlier query returned is ordinary two-step work, and blocking it would
    break more than it protects.

    Both are easy to miss, because the printed answer looks about right. What
    is lost is the ability to re-run the query, which is the reason for
    showing it at all.
    """
    try:
        statement = sqlglot.parse_one(query, read="duckdb")
    except Exception:                                   # noqa: BLE001
        return None            # a parse failure is the SQL guard's business
    if statement is None:
        return None

    if not list(statement.find_all(exp.Table)):
        return ("That query reads from no table, so it only restates numbers "
                "already written into it and cannot be re-run when the data "
                "changes. Write one query that derives the figure from the "
                "tables: build the parts in a WITH clause or sub-queries, "
                "then combine them in SQL.")

    returned_before = _numbers_already_returned(earlier)
    if not returned_before:
        return None

    for literal in _literals_being_calculated_with(statement):
        text = str(literal.this)
        if _significant_digits(text) < MIN_DIGITS_TO_LOOK_COPIED:
            continue
        try:
            value = float(text)
        except ValueError:
            continue
        if value in returned_before:
            return (f"The number {text} in that query came from an earlier "
                    "result, not from the data. Hard-coding it makes the "
                    "query wrong as soon as the data changes. Derive it in "
                    "SQL instead, with a WITH clause or a sub-query, so this "
                    "one query computes the whole answer.")
    return None


# ---------------------------------------------------------------------------
# The toolbox
# ---------------------------------------------------------------------------

@dataclass
class ToolBox:
    """
    Holds the data and runs the tools.

    One ToolBox serves one question. It keeps the last successful result and
    the last chart request, which is how the UI knows what table and chart to
    show when the agent has finished talking.
    """
    store: DataStore
    executor: Executor
    calls: list[ToolCallRecord] = field(default_factory=list)
    results: list[QueryResult] = field(default_factory=list)   # every successful query
    last_result: QueryResult | None = None
    chart_request: ChartRequest | None = None
    chart_result: QueryResult | None = None   # the result the chart is drawn from
    failed_sql_attempts: int = 0        # how many times the agent had to fix itself

    @classmethod
    def for_store(cls, store: DataStore, **executor_options: Any) -> "ToolBox":
        return cls(store=store, executor=Executor(store, **executor_options))

    def definitions(self) -> list[dict[str, Any]]:
        return TOOL_DEFINITIONS

    def close(self) -> None:
        self.executor.close()

    # -- the tools themselves ------------------------------------------------

    def _list_tables(self) -> str:
        if not self.store.tables:
            return "There are no tables loaded."
        lines = ["These tables are available:"]
        for table in self.store.tables.values():
            columns = ", ".join(str(c) for c in table.frame.columns)
            lines.append(
                f'- "{table.name}": {table.n_rows:,} rows, {table.n_cols} columns '
                f"({columns})"
            )
        return "\n".join(lines)

    def _describe_table(self, table_name: str) -> str:
        table = self.store.get(table_name)
        if table is None:
            available = ", ".join(f'"{n}"' for n in self.store.table_names())
            raise ValueError(
                f'There is no table called "{table_name}". '
                f"The tables available are: {available}."
            )
        return describe_table(table, include_value_hints=True)

    def _find_values(self, table_name: str, column_name: str, search_text: str) -> str:
        """
        Show the real spellings in a column that resemble a search term.

        This exists because of the single most damaging failure in testing:
        asked about Iran, the agent filtered on country = 'Iran', got nothing
        back on a date where the only spelling was 'Iran (Islamic Republic
        of)', and concluded there was no data. A zero-row result looks like an
        answer, so nothing warns you. Being able to ask "how is this actually
        written?" turns that dead end into a lookup.
        """
        table = self.store.get(table_name)
        if table is None:
            available = ", ".join(f'"{n}"' for n in self.store.table_names())
            raise ValueError(
                f'There is no table called "{table_name}". Available: {available}.'
            )

        frame = table.frame
        match = next((c for c in frame.columns
                      if str(c).lower() == str(column_name).strip().lower()), None)
        if match is None:
            raise ValueError(
                f'There is no column "{column_name}" in "{table.name}". '
                f"Its columns are: {', '.join(str(c) for c in frame.columns)}."
            )

        series = frame[match].dropna()
        if series.empty:
            return f'Column "{match}" in "{table.name}" has no values at all.'

        counts = series.astype(str).value_counts()
        needle = str(search_text).strip().lower()
        if not needle:
            raise ValueError("Give a search term to look for.")

        needle_tokens = _tokens(needle)
        scored: list[tuple[float, str, int]] = []
        for value, count in counts.items():
            score = _similarity(needle, needle_tokens, str(value))
            if score >= MATCH_THRESHOLD:
                scored.append((score, str(value), int(count)))

        if not scored:
            sample = ", ".join(f"'{v}'" for v in list(counts.index[:5]))
            return (
                f'No value in "{match}" resembles "{search_text}". '
                f"The column has {len(counts):,} distinct values, for example: {sample}. "
                "The thing you are looking for may genuinely not be in this data."
            )

        scored.sort(key=lambda row: (-row[0], -row[2]))
        shown = scored[:VALUES_SHOWN_TO_MODEL]
        lines = [
            f'Values in "{match}" that resemble "{search_text}" '
            f"({len(scored)} found, showing {len(shown)}):"
        ]
        for _, value, count in shown:
            lines.append(f"  - '{value}'  ({count:,} rows)")
        if len(shown) > 1:
            lines.append(
                "More than one spelling matched. If they are the same thing, "
                "include all of them in your filter, e.g. WHERE col IN (...)."
            )
        return "\n".join(lines)

    def _run_sql(self, query: str) -> str:
        """
        Run a query. On failure, raise with a readable message.

        The agent loop turns that message into the tool's reply, which is
        exactly what lets the model repair its own SQL.
        """
        # Refuse a query that cannot stand on its own BEFORE running it. This
        # goes down the same path as a SQL error, so the agent repairs it
        # itself rather than the user being shown a figure they cannot check.
        problem = derivation_problem(query, self.results)
        if problem is not None:
            self.failed_sql_attempts += 1
            raise ValueError(problem)

        try:
            result = self.executor.run(query)
        except (UnsafeSQLError, QueryError) as error:
            self.failed_sql_attempts += 1
            raise ValueError(str(error)) from error

        self.last_result = result
        self.results.append(result)

        header = f"The query returned {result.row_count:,} row(s)."
        if result.notes:
            header += " " + " ".join(result.notes)
        if result.is_empty:
            header += (
                " No rows matched. That usually means a filter value does not exist in "
                "the data -- check the possible values in the schema before retrying."
            )
        return f"{header}\n\n{result.to_markdown(max_rows=ROWS_SHOWN_TO_MODEL)}"

    def _make_chart(self, chart_type: str, x: str | None, y: str | None, title: str) -> str:
        """
        Prepare a chart of a query result.

        Subtle but important: the agent often runs one more query *after* the
        one it actually wants to chart (say, a follow-up total). Charting
        simply "the last result" therefore drew the wrong table -- and
        labelled it with axes that were not even in it.

        So instead of assuming, we search backwards through the results for
        the most recent one that genuinely contains the requested columns. If
        no result has them, that is reported as an error, which sends the
        agent round the loop again to re-run the query it meant to chart.
        """
        usable = [result for result in self.results if not result.is_empty]
        if not usable:
            raise ValueError(
                "There is no query result to chart yet. Call run_sql first, and "
                "make sure it returns rows."
            )

        wanted = [str(column) for column in (x, y) if column]
        chosen: QueryResult | None = None
        for result in reversed(usable):
            if all(column in result.column_names for column in wanted):
                chosen = result
                break

        if chosen is None:
            latest_columns = ", ".join(usable[-1].column_names)
            raise ValueError(
                f"No query result has the columns you asked to chart ({', '.join(wanted)}). "
                f"The most recent result has these columns: {latest_columns}. "
                "Either chart those columns, or run the query you want to chart again."
            )

        self.chart_request = ChartRequest(
            chart_type=str(chart_type or "").strip(),
            x=(x or None), y=(y or None), title=(title or ""),
        )
        self.chart_result = chosen

        note = ""
        if chosen is not usable[-1]:
            note = (" It uses the earlier result that actually contains those "
                    "columns, not your most recent query.")
        return (
            f"A {self.chart_request.chart_type} chart has been prepared and will be "
            f"shown to the user.{note} Now write your final answer in words -- do not "
            "call make_chart again."
        )

    # -- dispatch ------------------------------------------------------------

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> ToolCallRecord:
        """
        Run one tool by name and always return a record -- never raise.

        Returning a record for failures too is the point: the agent must be
        able to *see* that something went wrong in order to fix it.
        """
        arguments = arguments or {}
        started = time.perf_counter()

        try:
            if name == "list_tables":
                observation = self._list_tables()
            elif name == "describe_table":
                observation = self._describe_table(str(arguments.get("table_name", "")))
            elif name == "find_values":
                observation = self._find_values(
                    table_name=str(arguments.get("table_name", "")),
                    column_name=str(arguments.get("column_name", "")),
                    search_text=str(arguments.get("search_text", "")),
                )
            elif name == "run_sql":
                observation = self._run_sql(str(arguments.get("query", "")))
            elif name == "make_chart":
                observation = self._make_chart(
                    chart_type=str(arguments.get("chart_type", "")),
                    x=arguments.get("x"),
                    y=arguments.get("y"),
                    title=str(arguments.get("title", "")),
                )
            else:
                raise ValueError(
                    f"There is no tool called '{name}'. "
                    f"The tools available are: {', '.join(TOOL_NAMES)}."
                )

            record = ToolCallRecord(
                name=name, arguments=arguments, ok=True, observation=observation,
                duration_seconds=time.perf_counter() - started,
            )

        except Exception as error:   # noqa: BLE001 - reported back to the model
            message = str(error) or type(error).__name__
            record = ToolCallRecord(
                name=name, arguments=arguments, ok=False,
                observation=f"ERROR: {message}", error=message,
                duration_seconds=time.perf_counter() - started,
            )

        self.calls.append(record)
        return record
