"""
Tests for the agent loop (Phase 3).

    python tests/test_agent.py              # fast, no API key needed
    python tests/test_agent.py --live       # also asks the real model 5 questions

The interesting tests here use a *fake* LLM instead of the real one. That is
deliberate. Self-correction is the headline feature, and "run it and hope the
model makes a mistake" is not a test. With a scripted fake model I can force
the exact sequence I want -- a broken query, then a fixed one -- and prove the
loop recovers, every single time, in under a second and for free.

The --live run then checks the real thing end to end.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import logger                                        # noqa: E402
from src.agent import (CLARIFY_PHRASE, REFUSAL_PHRASE,         # noqa: E402
                       SYSTEM_PROMPT, Agent,
                       _looks_like_a_clarification, _looks_like_a_refusal)
from src.data_loader import load_sample_dataset               # noqa: E402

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
# A fake model, so we can script exactly what it replies
# ---------------------------------------------------------------------------

@dataclass
class FakeFunction:
    name: str
    arguments: str


@dataclass
class FakeToolCall:
    id: str
    function: FakeFunction


@dataclass
class FakeMessage:
    content: str | None = None
    tool_calls: list[FakeToolCall] = field(default_factory=list)


@dataclass
class FakeChoice:
    message: FakeMessage


@dataclass
class FakeResponse:
    choices: list[FakeChoice]


class FakeClient:
    """
    Stands in for the Groq client.

    Give it a list of replies; it hands them out one per turn. Each reply is
    either ("tool", name, arguments_dict) or ("text", the final answer).
    """

    def __init__(self, replies: list[tuple]) -> None:
        self.replies = list(replies)
        self.turns = 0
        self.conversations: list[list[dict[str, Any]]] = []

        fake_client = self

        class Completions:
            def create(self, **kwargs: Any) -> FakeResponse:
                fake_client.turns += 1
                fake_client.conversations.append(list(kwargs.get("messages", [])))

                if not fake_client.replies:
                    return FakeResponse([FakeChoice(FakeMessage(content="(no more replies)"))])

                reply = fake_client.replies.pop(0)
                if reply[0] == "tool":
                    import json
                    _, name, arguments = reply
                    call = FakeToolCall(
                        id=f"call_{fake_client.turns}",
                        function=FakeFunction(name=name, arguments=json.dumps(arguments)),
                    )
                    return FakeResponse([FakeChoice(FakeMessage(content="", tool_calls=[call]))])
                return FakeResponse([FakeChoice(FakeMessage(content=reply[1]))])

        class Chat:
            completions = Completions()

        self.chat = Chat()


def make_agent(store, replies: list[tuple], **options: Any) -> tuple[Agent, FakeClient]:
    """Build an Agent wired to a scripted fake model."""
    agent = Agent(store, api_key="test-key-not-used", **options)
    fake = FakeClient(replies)
    agent._client = fake            # swap the real client for the fake one
    return agent, fake


# ---------------------------------------------------------------------------
# 1. Self-correction
# ---------------------------------------------------------------------------

def test_self_correction(store) -> None:
    print("\n1. The agent fixes its own broken SQL")

    agent, fake = make_agent(store, [
        # Turn 1: a query using a column that does not exist.
        ("tool", "run_sql", {"query": "SELECT SUM(revenue) AS total FROM sales"}),
        # Turn 2: having seen the error, a correct query.
        ("tool", "run_sql", {"query":
            "SELECT SUM(quantity * unit_price * (1 - discount)) AS total FROM sales"}),
        # Turn 3: the final answer.
        ("text", "Total revenue is 103,437,000 rupees."),
    ])
    outcome = agent.ask("What is total revenue?", log=False)

    check("it succeeded in the end", outcome.success, outcome.answer)
    check("one self-correction was counted", outcome.self_corrections == 1,
          f"got {outcome.self_corrections}")
    check("it took two SQL attempts", len(outcome.steps) == 2, f"got {len(outcome.steps)}")
    check("the first attempt is recorded as failed", not outcome.steps[0].ok)
    check("the second attempt is recorded as succeeded", outcome.steps[1].ok)
    check("the SQL reported is the working one",
          outcome.sql is not None and "unit_price" in outcome.sql, str(outcome.sql))
    check("a result table came back", outcome.result is not None and outcome.result.row_count == 1)

    # The important bit: the error text was actually fed back to the model.
    last_conversation = fake.conversations[-1]
    tool_replies = [m for m in last_conversation if m.get("role") == "tool"]
    first_reply = tool_replies[0]["content"] if tool_replies else ""
    check("the error message was fed back to the model",
          "ERROR" in first_reply and "revenue" in first_reply, first_reply[:90])


# ---------------------------------------------------------------------------
# 2. Refusing when the data cannot answer
# ---------------------------------------------------------------------------

def test_refusal(store) -> None:
    print("\n2. The agent says so when the data cannot answer")

    agent, _ = make_agent(store, [
        ("text", f"That {REFUSAL_PHRASE} - there is no cost column, so profit "
                 f"cannot be worked out."),
    ])
    outcome = agent.ask("What was the profit per product?", log=False)

    check("a refusal is marked as a refusal", outcome.refused, outcome.answer)
    check("a refusal still counts as handled, not an error", outcome.success)
    check("no SQL is reported for a refusal", outcome.sql is None, str(outcome.sql))

    # The wording detector itself.
    check("detector spots the exact phrase", _looks_like_a_refusal(f"This {REFUSAL_PHRASE}."))
    check("detector spots a paraphrase",
          _looks_like_a_refusal("There is no column for supplier in the data."))
    check("detector does not fire on a normal answer",
          not _looks_like_a_refusal("South fell the most, down 3.2 million rupees."))


# ---------------------------------------------------------------------------
# 2b. Asking what the question meant, instead of guessing
# ---------------------------------------------------------------------------

def test_clarification(store) -> None:
    print("\n2b. The agent can ask what an unclear question meant")

    agent, _ = make_agent(store, [
        ("text", f"{CLARIFY_PHRASE}: 'best' could mean the highest revenue or "
                 f"the most units sold, and those are different products. "
                 f"Which would you like?"),
    ])
    outcome = agent.ask("Which is our best product?", log=False)

    check("it is marked as a clarification", outcome.needs_clarification,
          outcome.answer[:90])
    check("a clarification is NOT a refusal", not outcome.refused)
    check("asking back still counts as handled, not an error", outcome.success)
    check("no SQL is reported", outcome.sql is None, str(outcome.sql))
    # The critical regression: running no query is CORRECT here, and must not
    # trip the "answered without querying" guard that protects rule 2.
    check("it is not rejected for running no query",
          "could not answer" not in outcome.answer.lower(), outcome.answer[:90])
    check("the user sees the question it asked", "?" in outcome.answer)

    # A plain answer must still not be mistaken for a clarification.
    agent, _ = make_agent(store, [
        ("tool", "run_sql", {"query": "SELECT COUNT(*) AS n FROM sales"}),
        ("text", "There are 4,974 orders."),
    ])
    plain = agent.ask("How many orders are there?", log=False)
    check("a normal answer is not flagged as a clarification",
          not plain.needs_clarification, plain.answer[:80])


# ---------------------------------------------------------------------------
# 2c. A measure the data does not hold is refused, not turned into a menu
# ---------------------------------------------------------------------------

def test_missing_metric_is_refused_not_clarified(store) -> None:
    print("\n2c. A measure that is not in the data is refused, not substituted")

    # The shape of the real failure. Asked for a customer satisfaction score,
    # which the complaints data does not hold at all, the agent asked which
    # stand-in the user would like -- as though the problem were unclear
    # wording rather than missing data. The user cannot tell a timely-response
    # rate offered under the name "satisfaction score" from the real thing,
    # which makes this worse than saying no.
    agent, _ = make_agent(store, [
        ("text", f"{CLARIFY_PHRASE}: there is no satisfaction score here, but "
                 f"I could use the timely-response rate instead. Which would "
                 f"you like?"),
    ])
    wrong = agent.ask("What is the average customer satisfaction score?", log=False)
    check("offering a stand-in does NOT count as a refusal",
          not wrong.refused, wrong.answer[:90])
    check("it is recorded as a clarification, so the benchmark scores it wrong",
          wrong.needs_clarification, wrong.answer[:90])

    # What the prompt now asks for instead: refuse in the first sentence, then
    # name the columns that do exist as *different* things to ask about.
    agent, _ = make_agent(store, [
        ("text", f"That {REFUSAL_PHRASE} - sales holds no satisfaction or "
                 f"rating column, so no satisfaction score can be calculated. "
                 f"It does record quantity and revenue per order, which you "
                 f"could ask about instead."),
    ])
    right = agent.ask("What is the average customer satisfaction score?", log=False)
    check("a plain refusal is marked as a refusal", right.refused, right.answer[:90])
    check("and is not mistaken for a question about meaning",
          not right.needs_clarification, right.answer[:90])
    check("naming the columns that do exist does not stop it being a refusal",
          "quantity" in right.answer and right.refused)
    check("no figure is attached to the columns it names",
          not any(ch.isdigit() for ch in right.answer), right.answer[:90])

    # The two detectors must disagree about these two answers, in this
    # direction. The clarification check runs first in the agent, so a refusal
    # that ends in a question would be filed as a clarification -- which is
    # why the prompt tells it to refuse in a statement.
    check("detector: the stand-in offer reads as a clarification",
          _looks_like_a_clarification(wrong.answer))
    check("detector: the refusal does not read as a clarification",
          not _looks_like_a_clarification(right.answer))
    check("detector: the refusal reads as a refusal",
          _looks_like_a_refusal(right.answer))

    # Tie the behaviour back to the instruction, so deleting the rule breaks
    # a test rather than quietly costing accuracy on the next benchmark.
    # The prompt is checked as the model receives it -- placeholders filled
    # in, and line wrapping flattened, so that re-wrapping a paragraph does
    # not fail a test about its meaning.
    print("   (the instruction behind it)")
    filled = SYSTEM_PROMPT.format(schema="(schema here)",
                                  refusal_phrase=REFUSAL_PHRASE,
                                  clarify_phrase=CLARIFY_PHRASE)
    prompt = " ".join(filled.split())
    check("the prompt forbids passing off a different measure",
          "NEVER offer a different measure" in prompt)
    check("the prompt forbids offering substitutes as a choice",
          "never ask which substitute" in prompt)
    check("the prompt still permits naming related columns",
          "name, in one further sentence, the related columns that do exist"
          in prompt)
    check("the prompt bars a figure beside those columns",
          "never with a figure attached" in prompt)
    check("the ask-back rule is gated on the reading being computable",
          "can actually be computed from the columns listed above" in prompt)
    check("a worked example is included", "Example E" in prompt)

    # And the example's own model answer must survive the detectors, because
    # that is the wording the model copies.
    block = prompt[prompt.index("Example E"):prompt.index("Example F")]
    shown = block[block.index('Answer: "') + len('Answer: "'):]
    shown = shown[:shown.index('"')]
    check("the example's answer is classified as a refusal",
          _looks_like_a_refusal(shown), shown[:90])
    check("the example's answer asks no question", "?" not in shown, shown[:90])
    check("the example shows the wrong behaviour too, to be avoided",
          "Wrong:" in block and CLARIFY_PHRASE in block)


# ---------------------------------------------------------------------------
# 3. An answer with no query behind it is not accepted
# ---------------------------------------------------------------------------

def test_answer_must_come_from_a_query(store) -> None:
    print("\n3. An answer invented without running SQL is rejected")

    agent, _ = make_agent(store, [
        ("text", "Total revenue was about 95 million rupees."),   # never ran a query
    ])
    outcome = agent.ask("What is total revenue?", log=False)

    check("an answer with no query behind it is not reported as success",
          not outcome.success, outcome.answer)
    check("the user is told why, not given the invented number",
          "95 million" not in outcome.answer, outcome.answer)


# ---------------------------------------------------------------------------
# 3b. A failure after a successful query still shows the result
# ---------------------------------------------------------------------------

def test_partial_result_is_kept(store) -> None:
    print("\n3b. If the summary fails, the query result is still shown")

    class FailsAfterQuery(FakeClient):
        """Answers the first turn with a query, then dies like a rate limit."""

        def __init__(self) -> None:
            super().__init__([
                ("tool", "run_sql",
                 {"query": "SELECT COUNT(*) AS n FROM sales"}),
            ])
            outer = self

            class Completions:
                def create(self, **kwargs):
                    outer.turns += 1
                    outer.conversations.append(list(kwargs.get("messages", [])))
                    if outer.replies:
                        import json
                        _, name, arguments = outer.replies.pop(0)
                        call = FakeToolCall(
                            id=f"call_{outer.turns}",
                            function=FakeFunction(name=name,
                                                  arguments=json.dumps(arguments)),
                        )
                        return FakeResponse(
                            [FakeChoice(FakeMessage(content="", tool_calls=[call]))])
                    raise RuntimeError("rate limit reached")

            class Chat:
                completions = Completions()

            self.chat = Chat()

    agent = Agent(store, api_key="test-key-not-used")
    agent._client = FailsAfterQuery()
    # The retry path is real and now waits out a full token-refill minute, so
    # stub the sleeping out -- we are testing what happens after it gives up,
    # not how long it is prepared to wait.
    import src.agent as agent_module
    real_sleep = agent_module.time.sleep
    agent_module.time.sleep = lambda _seconds: None
    try:
        outcome = agent.ask("How many rows are there?", log=False)
    finally:
        agent_module.time.sleep = real_sleep

    check("it is not reported as a success", not outcome.success)
    check("the result table is kept", outcome.result is not None
          and outcome.result.row_count == 1)
    check("the SQL is kept", outcome.sql is not None and "COUNT" in outcome.sql.upper())
    check("the message says the result is still there",
          "result table" in outcome.answer.lower(), outcome.answer[:120])


# ---------------------------------------------------------------------------
# 4. The step cap
# ---------------------------------------------------------------------------

def test_step_cap(store) -> None:
    print("\n4. A looping agent is stopped by the step cap")

    # A model that only ever calls list_tables, for ever.
    agent, fake = make_agent(
        store,
        [("tool", "list_tables", {})] * 50,
        max_steps=4,
    )
    outcome = agent.ask("Go round in circles please", log=False)

    check("it stopped instead of looping for ever", not outcome.success)
    check("it used no more than the cap", fake.turns <= 4, f"{fake.turns} turns")
    check("the message is friendly, not a stack trace",
          "could not work this out" in outcome.answer.lower(), outcome.answer)


# ---------------------------------------------------------------------------
# 5. Charts bind to the right result
# ---------------------------------------------------------------------------

def test_chart_binding(store) -> None:
    print("\n5. A chart is drawn from the result that has the charted columns")

    agent, _ = make_agent(store, [
        ("tool", "run_sql", {"query":
            "SELECT region, SUM(quantity) AS units FROM sales GROUP BY region"}),
        # A follow-up query with completely different columns.
        ("tool", "run_sql", {"query": "SELECT COUNT(*) AS n FROM sales"}),
        # Charting the first result's columns, after the second query ran.
        ("tool", "make_chart", {"chart_type": "bar", "x": "region", "y": "units",
                                "title": "Units by region"}),
        ("text", "North sold the most units."),
    ])
    outcome = agent.ask("Units by region, and the total row count?", log=False)

    check("a chart was requested", outcome.chart_request is not None)
    check("the chart is bound to the result holding region/units",
          outcome.chart_result is not None
          and set(outcome.chart_result.column_names) == {"region", "units"},
          str(outcome.chart_result.column_names if outcome.chart_result else None))
    check("the answer still rests on the most recent query",
          outcome.result is not None and outcome.result.column_names == ["n"],
          str(outcome.result.column_names if outcome.result else None))
    check("the UI is told the chart came from a different query",
          outcome.chart_is_from_another_query)


# ---------------------------------------------------------------------------
# 6. Logging
# ---------------------------------------------------------------------------

def test_logging(store) -> None:
    print("\n6. Each question is written to the log")

    logger.clear_log()
    agent, _ = make_agent(store, [
        ("tool", "run_sql", {"query": "SELECT COUNT(*) AS n FROM sales"}),
        ("text", "There are 4,974 rows."),
    ])
    agent.ask("How many rows are there?", log=True)

    frame = logger.read_log()
    check("one row was logged", len(frame) == 1, f"got {len(frame)}")
    if len(frame):
        row = frame.iloc[0]
        check("the question was logged", row["question"] == "How many rows are there?")
        check("success was logged", bool(row["success"]))
        check("the SQL was logged", "COUNT" in str(row["sql"]).upper())
    logger.clear_log()


# ---------------------------------------------------------------------------
# Optional: ask the real model
# ---------------------------------------------------------------------------

LIVE_QUESTIONS = [
    ("sales", "Which region's sales dropped the most last quarter?", "answer"),
    ("sales", "What are the top 3 products by revenue?", "answer"),
    ("shop_orders", "Which customer segment has the highest average order value?", "answer"),
    ("shop_orders", "How many customers have never placed an order?", "answer"),
    ("sales", "What is the profit margin per product and who is our best supplier?", "refusal"),
]


def test_live() -> None:
    print("\n7. Asking the real model (needs GROQ_API_KEY)")
    for dataset, question, expectation in LIVE_QUESTIONS:
        store = load_sample_dataset(dataset)
        try:
            agent = Agent(store)
            outcome = agent.ask(question, log=False)
            if expectation == "refusal":
                check(f"[{dataset}] refused: {question[:46]}", outcome.refused, outcome.answer[:90])
            else:
                check(f"[{dataset}] answered in {outcome.duration_seconds:.0f}s, "
                      f"{outcome.self_corrections} correction(s): {question[:40]}",
                      outcome.success and not outcome.refused, outcome.answer[:90])
                print(f"        -> {outcome.answer[:140]}")
        except Exception as error:
            check(f"[{dataset}] {question[:46]}", False, f"{type(error).__name__}: {error}")
        finally:
            store.cleanup()


def test_rate_limit_messages() -> None:
    print("\n3c. The two Groq limits give opposite advice, and are told apart")

    import src.agent as agent_module

    # Real message text taken from a live Groq 429 during the evaluation runs.
    per_day = Exception(
        "Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` in "
        "organization `org_x` service tier `on_demand` on tokens per day (TPD): "
        "Limit 200000, Used 197457, Requested 3094. Please try again in 3m58.032s."
    )
    per_minute = Exception(
        "Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` on "
        "tokens per minute (TPM): Limit 8000, Used 7900, Requested 3000."
    )

    day_text = agent_module._readable_api_error(per_day)
    minute_text = agent_module._readable_api_error(per_minute)

    check("the daily cap says it is done for today", "today" in day_text.lower(), day_text)
    check("the daily cap does NOT tell you to wait seconds",
          "few seconds" not in day_text.lower(), day_text)
    check("the daily cap reassures that the question was fine",
          "nothing is wrong" in day_text.lower(), day_text)
    check("the per-minute cap does tell you to wait",
          "wait" in minute_text.lower(), minute_text)

    # Retrying the daily cap cannot succeed, so the agent must not sit in backoff.
    check("the daily cap is recognised as not worth retrying",
          agent_module._is_daily_limit(per_day))
    check("the per-minute cap is still worth retrying",
          not agent_module._is_daily_limit(per_minute)
          and agent_module._is_rate_limit(per_minute))


def main() -> int:
    live = "--live" in sys.argv

    print("=" * 74)
    print("DataPilot agent tests" + ("  (including live model calls)" if live else ""))
    print("=" * 74)

    store = load_sample_dataset("sales")
    try:
        test_self_correction(store)
        test_refusal(store)
        test_clarification(store)
        test_missing_metric_is_refused_not_clarified(store)
        test_answer_must_come_from_a_query(store)
        test_partial_result_is_kept(store)
        test_rate_limit_messages()
        test_step_cap(store)
        test_chart_binding(store)
        test_logging(store)
    finally:
        store.cleanup()

    if live:
        test_live()

    print("\n" + "=" * 74)
    print(f"{PASSED} passed, {FAILED} failed")
    print("=" * 74)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
