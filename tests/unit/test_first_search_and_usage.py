"""Session 15: the agent's forced first search, and model usage per answer. No network."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from rag_assistant.agent.orders import OrderStore
from rag_assistant.llm import add_usage, transport_stats, usage_since, usage_snapshot, usage_split
from tests.unit.test_mcp import UK, _v10, catalogue, orders  # noqa: F401 - fixtures


def test_agent_search_first_runs_the_knowledge_tool_before_the_model(
    orders: OrderStore,  # noqa: F811 - the imported fixture
    catalogue: dict,  # noqa: F811 - the imported fixture
) -> None:
    """The model's first reply is already the answer: our code ran the search, through the
    same MCP tool (audited, passages numbered), and it counts as one tool call."""
    pipeline = _v10(orders, catalogue, [AIMessage("Opened earbuds: 15 days [K1].")])
    try:
        answer = pipeline.answer("Can I return opened earbuds?", UK, first_search=True)
    finally:
        pipeline.close()
    run = answer.agent
    assert run.first_search
    assert run.tools_used == ["search_knowledge_base"]
    assert run.tool_calls == 1 and run.model_calls == 1
    assert [p.doc_id for p in run.passages] == ["returns-uk-2026"]


def test_without_first_search_the_model_starts_alone(
    orders: OrderStore,  # noqa: F811 - the imported fixture
    catalogue: dict,  # noqa: F811 - the imported fixture
) -> None:
    """The default is unchanged: no tool call unless the model asks."""
    pipeline = _v10(orders, catalogue, [AIMessage("Please tell me more.")])
    try:
        answer = pipeline.answer("Hello", UK)
    finally:
        pipeline.close()
    assert answer.agent.tools_used == [] and not answer.agent.first_search


def test_usage_is_counted_per_model_from_the_response() -> None:
    """Prompt and completion tokens come from the reply's usage; deltas per model."""
    assert usage_split(b'{"usage": {"prompt_tokens": 120, "completion_tokens": 30}}') == (120, 30)
    assert usage_split(b"not json") == (0, 0)
    before = usage_snapshot()
    stats = transport_stats("test/usage-model")
    stats.requests += 2
    stats.prompt_tokens += 300
    stats.completion_tokens += 40
    delta = usage_since(before)
    assert delta["test/usage-model"] == {
        "requests": 2,
        "prompt_tokens": 300,
        "completion_tokens": 40,
    }
    assert usage_since(usage_snapshot()) == {}


def test_agent_and_server_usage_add_up() -> None:
    """The agent's own calls plus what the MCP server reported."""
    local = {"gpt-oss-120b": {"requests": 2, "prompt_tokens": 900, "completion_tokens": 100}}
    remote = {
        "gpt-oss-120b": {"requests": 1, "prompt_tokens": 500, "completion_tokens": 80},
        "gpt-oss-20b": {"requests": 1, "prompt_tokens": 300, "completion_tokens": 50},
    }
    total = add_usage(local, remote)
    assert total["gpt-oss-120b"] == {"requests": 3, "prompt_tokens": 1400, "completion_tokens": 180}
    assert total["gpt-oss-20b"]["requests"] == 1
