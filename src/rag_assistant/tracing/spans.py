"""Our own spans (Session 14): the steps OpenInference can't see inside.

``span(name, kind, **attributes)`` opens a span on the current trace. With tracing off,
OpenTelemetry's default tracer makes it a no-op, so the pipeline calls it
unconditionally. Attribute values are flattened to what OpenTelemetry accepts: strings,
numbers, booleans, or lists of them; anything else (dicts, nested lists) becomes JSON.

``retrieved(span, prefix, chunks)`` records chunks as OpenInference documents (id, score,
the first characters of the text), which Phoenix shows as a table. ``session.id`` and
``user.id`` come from OpenInference's context (``using_session``, ``using_user``), so our
spans and the auto-instrumented ones group under the same session in Phoenix.

MCP calls cross a process boundary: ``trace_meta()`` puts the W3C ``traceparent`` and the
session id into the request's ``_meta``, and the server continues the trace from it with
``context_from_meta``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from openinference.instrumentation import get_attributes_from_context
from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.trace import Span

TRACER_NAME = "rag_assistant"
KIND = "openinference.span.kind"
SNIPPET = 200  # characters of chunk text kept on a span
MAX_DOCUMENTS = 10


def attribute(value: Any) -> Any:
    """``value`` in a form OpenTelemetry accepts (primitives, flat lists, else JSON)."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)) and all(
        isinstance(v, (str, bool, int, float)) for v in value
    ):
        return list(value)
    return json.dumps(value, default=str, ensure_ascii=False)


def set_attributes(target: Span, values: Mapping[str, Any]) -> None:
    """Set every non-None value on ``target`` (flattened by ``attribute``)."""
    for key, value in values.items():
        if value is not None:
            target.set_attribute(key, attribute(value))


@contextmanager
def span(name: str, kind: str = "CHAIN", **attributes: Any) -> Iterator[Span]:
    """A span named ``name`` of OpenInference kind ``kind`` around the block.

    ``session.id`` and ``user.id`` from the OpenInference context are added, so the span
    groups with the session's other spans.
    """
    tracer = trace.get_tracer(TRACER_NAME)
    with tracer.start_as_current_span(name) as current:
        if current.is_recording():
            set_attributes(current, {KIND: kind, **dict(get_attributes_from_context())})
            set_attributes(current, attributes)
        yield current


def retrieved(target: Span, prefix: str, chunks: Sequence[Any], score: str = "score") -> None:
    """Record ``chunks`` (``RetrievedChunk``) as OpenInference documents under ``prefix``
    (``retrieval.documents`` or ``reranker.output_documents``)."""
    if not target.is_recording():
        return
    for i, chunk in enumerate(chunks[:MAX_DOCUMENTS]):
        base = f"{prefix}.{i}.document"
        value = getattr(chunk, score, None)
        set_attributes(
            target,
            {
                f"{base}.id": f"{chunk.doc_id}#{chunk.chunk_index}",
                f"{base}.score": None if value is None else float(value),
                f"{base}.content": chunk.text[:SNIPPET],
                f"{base}.metadata": {
                    "region": chunk.region,
                    "audience": chunk.audience,
                    "trust": chunk.trust,
                    "effective_date": chunk.effective_date,
                    "sources": list(getattr(chunk, "sources", ()) or ()),
                },
            },
        )


def trace_meta(session_id: str | None = None) -> dict[str, str]:
    """``_meta`` for an MCP request: the current ``traceparent`` (W3C) and session id.

    Empty when no span is recording (tracing off), so nothing extra is sent.
    """
    if not trace.get_current_span().is_recording():
        return {}
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    if session_id:
        carrier["session_id"] = session_id
    return carrier


def context_from_meta(meta: Mapping[str, Any] | None) -> otel_context.Context | None:
    """The trace context an MCP client sent in ``_meta`` (None if it sent none)."""
    if not meta or "traceparent" not in meta:
        return None
    return propagate.extract({k: str(v) for k, v in meta.items()})


@contextmanager
def continued(meta: Mapping[str, Any] | None) -> Iterator[None]:
    """Run the block inside the trace an MCP client sent (or the current one)."""
    ctx = context_from_meta(meta)
    if ctx is None:
        yield
        return
    token = otel_context.attach(ctx)
    try:
        yield
    finally:
        otel_context.detach(token)
