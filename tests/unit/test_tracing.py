"""Tracing (Session 14): off by default, local only, and no keys in any span.

The spans are collected with an in-memory exporter behind the same ``RedactingExporter``
the real setup uses (``build_provider``). ``get_tracer`` is patched for each test, so no
global tracer provider is installed and the other tests are untouched.

The end-to-end test runs the v10 agent over an in-memory MCP server (scripted model, no
network): a tool call, a draft, the approval pause and the approval decision. It then
checks that the server's spans joined the agent's trace through ``_meta``, and scans
every attribute for key-like strings and the configured key values.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from langchain_core.messages import AIMessage
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from rag_assistant.agent.orders import OrderStore
from rag_assistant.agent.session import ChatSession
from rag_assistant.config import Settings, TracingSettings, load_settings
from rag_assistant.tracing import spans
from rag_assistant.tracing.redact import REDACTED, RedactingExporter, find_secrets
from rag_assistant.tracing.setup import (
    CounterOutputFilter,
    NonLocalEndpointError,
    check_local,
    configured_secrets,
    init_tracing,
    tracing_enabled,
)
from tests.unit.conftest import OFFLINE_GROQ_KEY
from tests.unit.test_mcp import UK, _call, _v10, catalogue, orders  # noqa: F401 - fixtures

# Built at run time so no key-like literal sits in the source for secret scanners.
SENTINEL_GROQ = "gsk" + "_" + "Z9" * 20
SENTINEL_WEAVIATE = "weaviate-customer-" + "k3" * 12


@pytest.fixture
def collected(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Spans from this test, redacted with the sentinel secrets, kept in memory."""
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    redacting = RedactingExporter(memory, [SENTINEL_GROQ, SENTINEL_WEAVIATE])
    provider.add_span_processor(SimpleSpanProcessor(redacting))
    monkeypatch.setattr(trace, "get_tracer", lambda name, *a, **k: provider.get_tracer(name))
    yield memory
    provider.shutdown()


def attribute_text(span: ReadableSpan) -> list[str]:
    """Every attribute and event value of a span, as text."""
    values = [str(v) for v in (span.attributes or {}).values()]
    values += [str(v) for e in span.events for v in (e.attributes or {}).values()]
    return values


# ------------------------------------------------------------------ the switch


def test_tracing_is_off_by_default(
    monkeypatch: pytest.MonkeyPatch, offline_settings: Settings
) -> None:
    """No TRACING variable and enabled: false (configs/base.yaml) means off, and
    init_tracing then installs nothing."""
    monkeypatch.delenv("TRACING", raising=False)
    assert offline_settings.phoenix.enabled is False
    assert tracing_enabled(TracingSettings(), environ={}) is False
    assert init_tracing(offline_settings, "test") is False
    assert not trace.get_current_span().is_recording()


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_tracing_env_var_switches_it_on(value: str) -> None:
    """TRACING=1 (or true/yes/on) turns tracing on without touching the config."""
    assert tracing_enabled(TracingSettings(), environ={"TRACING": value})


def test_an_unset_or_zero_env_var_leaves_it_off() -> None:
    """TRACING=0 or empty doesn't count."""
    assert not tracing_enabled(TracingSettings(), environ={"TRACING": "0"})
    assert not tracing_enabled(TracingSettings(), environ={"TRACING": ""})


def test_without_tracing_spans_cost_nothing_and_send_no_meta() -> None:
    """The default tracer doesn't record, and MCP calls carry no _meta."""
    with spans.span("anything", value=1) as current:
        assert not current.is_recording()
        assert spans.trace_meta("session-1") == {}


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://localhost:6006/v1/traces",
        "http://127.0.0.1:6006/v1/traces",
        "http://phoenix:6006/v1/traces",
    ],
)
def test_local_endpoints_are_accepted(endpoint: str) -> None:
    """This machine, or the compose service."""
    assert check_local(TracingSettings(endpoint=endpoint)) == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://app.phoenix.arize.com/v1/traces",
        "http://10.0.0.5:6006/v1/traces",
        "http://localhost.evil.example/v1/traces",
        "not a url",
    ],
)
def test_remote_endpoints_are_refused(endpoint: str) -> None:
    """Traces never leave the machine: anything else fails at start-up."""
    with pytest.raises(NonLocalEndpointError):
        check_local(TracingSettings(endpoint=endpoint))


# ------------------------------------------------------------------ redaction


def test_secrets_are_redacted_in_every_shape(collected: InMemorySpanExporter) -> None:
    """A key in a string, a list or a JSON-flattened dict never leaves the process."""
    with spans.span(
        "leaky",
        plain=f"key is {SENTINEL_GROQ}",
        listed=["ok", SENTINEL_WEAVIATE],
        nested={"headers": {"Authorization": "Bearer " + "x" * 30}},
        clean="15 days for opened audio",
    ):
        pass
    (span,) = collected.get_finished_spans()
    attrs = span.attributes or {}
    assert attrs["plain"] == REDACTED
    assert list(attrs["listed"]) == ["ok", REDACTED]
    assert attrs["nested"] == REDACTED
    assert attrs["clean"] == "15 days for opened audio"
    assert not any(
        find_secrets(v, [SENTINEL_GROQ, SENTINEL_WEAVIATE]) for v in attribute_text(span)
    )


def test_the_scan_would_catch_an_unredacted_key() -> None:
    """The check itself works: without redaction the sentinel is found."""
    assert find_secrets(f"x {SENTINEL_GROQ} y")
    assert find_secrets(f"x {SENTINEL_WEAVIATE} y", [SENTINEL_WEAVIATE])
    assert not find_secrets("Opened audio: 15 days. Order VC-10002.")


def test_configured_secrets_are_the_settings_keys(offline_settings: Settings) -> None:
    """The redactor gets every configured key (values only in memory)."""
    assert configured_secrets(offline_settings) == [OFFLINE_GROQ_KEY]


def test_attributes_are_flattened_for_opentelemetry() -> None:
    """Dicts and nested lists become JSON; flat lists of primitives stay lists."""
    assert spans.attribute({"a": 1}) == '{"a": 1}'
    assert spans.attribute(("x", "y")) == ["x", "y"]
    assert spans.attribute([{"a": 1}]) == '[{"a": 1}]'
    assert spans.attribute(None) is None


# ------------------------------------------------------- end to end: v10 over MCP


def test_a_v10_turn_is_one_trace_with_no_keys(
    collected: InMemorySpanExporter,
    orders: OrderStore,  # noqa: F811 - the imported fixture
    catalogue: dict,  # noqa: F811 - the imported fixture
) -> None:
    """Agent, tool, MCP server, guard and approval spans share one trace and session,
    and no span holds a key."""
    pipeline = _v10(
        orders,
        catalogue,
        [
            _call("check_return_eligibility", {"order_id": "VC-10002"}, 1),
            _call(
                "draft_ticket", {"kind": "return", "order_id": "VC-10002", "reason": "opened"}, 2
            ),
            AIMessage(
                "Your AeroBuds Pro (VC-10002) can be returned until 2026-11-04. I've prepared a "
                "draft return ticket; nothing is sent until you approve it with the Approve "
                "control."
            ),
        ],
    )
    try:
        chat = ChatSession(pipeline, UK)
        answer = chat.send("Return my opened earbuds please")
        chat.approve(answer.agent.pending_draft)
    finally:
        pipeline.close()
    finished = collected.get_finished_spans()
    names = [s.name for s in finished]
    for expected in (
        "agent.answer",
        "tool.check_return_eligibility",
        "mcp.check_return_eligibility",
        "mcp.draft_ticket",
        "approval.pause",
        "approval.decide",
        "approval.approve",
    ):
        assert expected in names, (expected, names)
    by_name = {s.name: s for s in finished}
    agent, tool, server = (
        by_name["agent.answer"],
        by_name["tool.check_return_eligibility"],
        by_name["mcp.check_return_eligibility"],
    )
    # the MCP server's span continues the agent's trace, under the tool call's span
    assert server.context.trace_id == agent.context.trace_id == tool.context.trace_id
    assert server.parent is not None and server.parent.span_id == tool.context.span_id
    session_ids = {(s.attributes or {}).get("session.id") for s in (agent, tool, server)}
    assert session_ids == {chat.thread_id}
    for span in finished:
        for value in attribute_text(span):
            assert not find_secrets(value, [SENTINEL_GROQ, SENTINEL_WEAVIATE]), (span.name, value)


def test_the_tracing_switch_does_not_clash_with_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TRACING=1 is a plain switch: the settings still load (the block is named phoenix)."""
    monkeypatch.setenv("TRACING", "1")
    monkeypatch.setenv("GROQ_API_KEY", OFFLINE_GROQ_KEY)
    settings = load_settings(env_file=None)
    assert tracing_enabled(settings.phoenix)


def test_only_the_generations_counter_record_is_dropped() -> None:
    """The filter hides OpenInference's complaint about our int counter, nothing else."""
    import logging
    import sys

    def record(exc: Exception) -> logging.LogRecord:
        try:
            raise exc
        except type(exc):
            info = sys.exc_info()
        return logging.LogRecord("x", logging.ERROR, "f", 1, "Failed to get attribute.", (), info)

    keep = CounterOutputFilter().filter
    assert not keep(record(AssertionError("expected Iterable, found <class 'int'>")))
    assert keep(record(AssertionError("expected Mapping, found <class 'str'>")))
    assert keep(record(ValueError("anything else")))
