"""Keep secrets out of traces (Session 14).

Every span passes through ``RedactingExporter`` before it leaves the process. Any
attribute or event value that contains a key-like string is replaced with
``[redacted]``:

- the configured secrets themselves (the Groq key and the Weaviate keys, read from the
  settings and held only in memory);
- anything that looks like a key: ``gsk_...``, ``sk-...``, ``Bearer ...``,
  ``api_key=...``, ``password: ...``.

Prompts and answers are kept: they are fictional data, and traces go only to the local
Phoenix (``tracing/setup.py`` refuses any other endpoint). ``find_secrets`` is also what
the tests use to scan exported spans.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

REDACTED = "[redacted]"
KEY_PATTERNS = (
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}", re.IGNORECASE),
    re.compile(
        r"\b(api[_-]?key|password|passwd|secret|token|authorization)\s*[:=]\s*\S{8,}",
        re.IGNORECASE,
    ),
)
MIN_SECRET_LENGTH = 8  # shorter configured values are not treated as secrets


def find_secrets(text: str, secrets: Iterable[str] = ()) -> list[str]:
    """What in ``text`` looks like a key or equals a configured secret (empty: clean)."""
    found = [m.group(0) for pattern in KEY_PATTERNS for m in pattern.finditer(text)]
    found += [s for s in secrets if len(s) >= MIN_SECRET_LENGTH and s in text]
    return found


def redact_value(value: Any, secrets: Sequence[str]) -> Any:
    """``value`` with any secret-bearing string replaced (lists element by element)."""
    if isinstance(value, str):
        return REDACTED if find_secrets(value, secrets) else value
    if isinstance(value, (list, tuple)):
        return type(value)(redact_value(v, secrets) for v in value)
    return value


def redact_attributes(
    attributes: Mapping[str, Any] | None, secrets: Sequence[str]
) -> dict[str, Any]:
    """A copy of ``attributes`` with every secret-bearing value redacted."""
    return {key: redact_value(value, secrets) for key, value in (attributes or {}).items()}


def redact_span(span: ReadableSpan, secrets: Sequence[str]) -> ReadableSpan:
    """A copy of ``span`` whose attributes and event attributes are redacted."""
    events = [
        Event(e.name, redact_attributes(e.attributes, secrets), e.timestamp) for e in span.events
    ]
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=redact_attributes(span.attributes, secrets),
        events=events,
        links=span.links,
        kind=span.kind,
        status=span.status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class RedactingExporter(SpanExporter):
    """Redacts every span, then hands it to the real exporter."""

    def __init__(self, inner: SpanExporter, secrets: Sequence[str] = ()) -> None:
        """Wrap ``inner``; ``secrets`` are the configured key values to look for."""
        self._inner = inner
        self._secrets = [s for s in secrets if len(s) >= MIN_SECRET_LENGTH]

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Export redacted copies."""
        return self._inner.export([redact_span(span, self._secrets) for span in spans])

    def shutdown(self) -> None:
        """Shut the real exporter down."""
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Flush the real exporter."""
        return self._inner.force_flush(timeout_millis)
