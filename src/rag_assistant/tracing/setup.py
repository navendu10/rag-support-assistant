"""Switch tracing on (Session 14): a tracer provider that exports to the local Phoenix.

Tracing is **off** unless ``TRACING=1`` is set in the environment or ``phoenix.enabled``
in ``configs/base.yaml``. When it is off, nothing here runs: OpenTelemetry's default
tracer makes every span in ``tracing/spans.py`` a no-op.

When it is on, ``init_tracing``:

1. refuses any endpoint that isn't on this machine (``phoenix.allowed_hosts``), so traces
   can't be sent anywhere but the local Phoenix;
2. builds a tracer provider whose spans pass through ``RedactingExporter`` (no keys);
3. turns on OpenInference's LangChain instrumentation, which also covers LangGraph, so
   every model call, chain and tool call gets a span alongside ours.

Every entry point that answers questions calls it once: ``scripts/ask.py``,
``scripts/chat.py``, ``scripts/evaluate.py``, ``scripts/evaluate_agent.py`` and the MCP
server, which inherits ``TRACING`` from the agent that starts it.
"""

from __future__ import annotations

import atexit
import logging
import os
from urllib.parse import urlparse

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from rag_assistant.config import Settings, TracingSettings
from rag_assistant.tracing.redact import RedactingExporter

TRACING_ENV_VAR = "TRACING"
OPENINFERENCE_LOGGER = "openinference.instrumentation.langchain._tracer"
_TRUE = {"1", "true", "yes", "on"}
_state: dict[str, TracerProvider] = {}


class NonLocalEndpointError(ValueError):
    """The configured trace endpoint isn't on this machine."""


def tracing_enabled(cfg: TracingSettings, environ: dict[str, str] | None = None) -> bool:
    """Whether to trace: ``TRACING=1`` (or true/yes/on), or ``phoenix.enabled``."""
    env = os.environ if environ is None else environ
    return env.get(TRACING_ENV_VAR, "").strip().lower() in _TRUE or cfg.enabled


def check_local(cfg: TracingSettings) -> str:
    """The endpoint, if its host is allowed (this machine or the compose service).

    Raises:
        NonLocalEndpointError: for any other host, or a URL without one.
    """
    host = urlparse(cfg.endpoint).hostname
    if host is None or host not in cfg.allowed_hosts:
        raise NonLocalEndpointError(
            f"phoenix.endpoint must be local ({', '.join(cfg.allowed_hosts)}); got {host!r}"
        )
    return cfg.endpoint


def configured_secrets(settings: Settings) -> list[str]:
    """Every key in the settings, as plain text, for the redacting exporter only."""
    keys = [
        settings.groq_api_key,
        settings.weaviate_admin_key,
        settings.weaviate_customer_key,
        settings.weaviate_agent_key,
    ]
    return [k.get_secret_value() for k in keys if k is not None]


def build_provider(
    cfg: TracingSettings, service: str, exporter: SpanExporter, secrets: list[str]
) -> TracerProvider:
    """A tracer provider for ``service`` whose spans are redacted, then exported."""
    resource = Resource.create({"service.name": service, "openinference.project.name": cfg.project})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(RedactingExporter(exporter, secrets)))
    return provider


class CounterOutputFilter(logging.Filter):
    """Drops one harmless OpenInference log record.

    Our LangGraph states count answer generations in an int field named ``generations``.
    OpenInference reads any output with that key as an LLM result, fails its own type
    check, skips that one attribute and logs a traceback. The span itself is recorded.
    Renaming the field would change checkpointed state, so only this record is dropped;
    every other OpenInference message still shows.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Keep every record except the ``generations`` counter one."""
        exc = record.exc_info[1] if record.exc_info else None
        return not (
            isinstance(exc, AssertionError) and "expected Iterable, found <class 'int'>" in str(exc)
        )


def init_tracing(settings: Settings, service: str) -> bool:
    """Start tracing for this process if it is switched on; returns whether it is on.

    Safe to call more than once. Raises ``NonLocalEndpointError`` for a remote endpoint.
    """
    cfg = settings.phoenix
    if not tracing_enabled(cfg):
        return False
    if "provider" in _state:
        return True
    endpoint = check_local(cfg)
    provider = build_provider(
        cfg, service, OTLPSpanExporter(endpoint=endpoint), configured_secrets(settings)
    )
    trace.set_tracer_provider(provider)
    from openinference.instrumentation.langchain import LangChainInstrumentor

    LangChainInstrumentor().instrument(tracer_provider=provider)
    logging.getLogger(OPENINFERENCE_LOGGER).addFilter(CounterOutputFilter())
    _state["provider"] = provider
    atexit.register(provider.shutdown)  # flush the last spans on exit
    return True


def flush_tracing(timeout_millis: int = 5000) -> None:
    """Export every finished span now (no-op when tracing is off).

    The MCP server calls it after each tool call: its process is stopped when the agent
    closes the session, which can be before the batch exporter's next export.
    """
    provider = _state.get("provider")
    if provider is not None:
        provider.force_flush(timeout_millis)
