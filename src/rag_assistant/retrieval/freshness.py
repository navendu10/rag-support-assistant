"""Freshness (Session 14, stage v11): search only the documents in force on a date.

Each document is valid from its ``effective_date`` until its successor's effective date
(``superseded_by`` in the manifest), or forever if it has none. A document is **in
force** on a day ``D`` when ``valid_from <= D < valid_until``: on the successor's first
day the old version is already out. So, against the reference date 2026-11-01:

- ``returns-uk-2025-print`` (2025-01-01, superseded by 2026-04-01) is **superseded**;
- ``returns-uk-2026`` (2026-04-01, superseded by 2027-01-01) is **in force**;
- ``returns-uk-2027`` (2027-01-01) is **not yet in force**.

Ingestion writes ``valid_from`` and ``valid_until`` on every chunk as DATE properties,
and the search applies ``freshness_filter`` inside the Weaviate query, beside the region
filter, so stale and future chunks never reach ranking. The date is the reference date
(``configs/business_rules.yaml``), or an order's date passed by the agent's knowledge
tool (``as_of``), never later than the reference date.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from weaviate.classes.query import Filter
from weaviate.collections.classes.filters import _Filters

from rag_assistant.schemas import DocMetadata

# valid_until of a document with no successor. Not 9999-12-31: Weaviate stores a DATE as
# nanoseconds since 1970 in a signed 64-bit integer, which ends in 2262, and a later date
# silently breaks range filters (only 6 of 150 chunks matched before this was found).
FOREVER = date(2199, 12, 31)


@dataclass(frozen=True)
class Validity:
    """The days a document is in force: ``valid_from <= day < valid_until``."""

    valid_from: date
    valid_until: date = FOREVER

    def in_force(self, day: date) -> bool:
        """Whether the document applies on ``day``."""
        return self.valid_from <= day < self.valid_until

    def status(self, day: date) -> str:
        """``in_force``, ``superseded`` or ``not_yet_in_force`` on ``day``."""
        if day < self.valid_from:
            return "not_yet_in_force"
        return "in_force" if day < self.valid_until else "superseded"


def validity_map(docs: Iterable[DocMetadata]) -> dict[str, Validity]:
    """doc_id -> its validity, from each document's date and its successor's.

    Raises:
        KeyError: if a ``superseded_by`` names a document that isn't in ``docs``.
    """
    by_id = {d.doc_id: d for d in docs}
    return {
        doc.doc_id: Validity(
            doc.effective_date,
            FOREVER if doc.superseded_by is None else by_id[doc.superseded_by].effective_date,
        )
        for doc in by_id.values()
    }


def rfc3339(day: date) -> str:
    """A date as the RFC 3339 timestamp Weaviate's DATE properties store (midnight UTC)."""
    return f"{day.isoformat()}T00:00:00Z"


def _at_midnight(day: date) -> datetime:
    """Midnight UTC on ``day`` (the form ``rfc3339`` stores)."""
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def freshness_filter(day: date) -> _Filters:
    """A Weaviate filter for chunks in force on ``day``: ``valid_from <= day < valid_until``."""
    moment = _at_midnight(day)
    return Filter.all_of(
        [
            Filter.by_property("valid_from").less_or_equal(moment),
            Filter.by_property("valid_until").greater_than(moment),
        ]
    )


def combine(filters: Sequence[_Filters | None]) -> _Filters | None:
    """Every given filter must match (``None`` entries are skipped; all None: no filter)."""
    present = [f for f in filters if f is not None]
    if not present:
        return None
    return present[0] if len(present) == 1 else Filter.all_of(present)


@dataclass(frozen=True)
class AsOf:
    """The date a search uses, and whether a requested date was moved back to the
    reference date (a future date would expose policies not yet in force)."""

    day: date
    clamped: bool = False


def resolve_as_of(requested: date | None, reference: date) -> AsOf:
    """The search date: ``requested`` (an order's date), else the reference date.

    A date after the reference date is clamped to it: a customer can't search a policy
    that isn't in force yet by naming a future date.
    """
    if requested is None:
        return AsOf(reference)
    if requested > reference:
        return AsOf(reference, clamped=True)
    return AsOf(requested)


def in_force_ids(validity: Mapping[str, Validity], day: date) -> set[str]:
    """The doc_ids in force on ``day`` (what the freshness filter lets through)."""
    return {doc_id for doc_id, window in validity.items() if window.in_force(day)}
