"""Freshness (Session 14, v11): which documents are in force on a day, and the as_of date.

Dates are checked against the generated UK policy chain:
returns-uk-2025-print (2025-01-01) -> returns-uk-2026 (2026-04-01) -> returns-uk-2027
(2027-01-01), with the fixed reference date 2026-11-01. The order-date cases are dev
cases written for these tests; none is a golden or held-out question.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from rag_assistant.agent.rules import load_business_rules
from rag_assistant.agent.tools import (
    APPROVAL_TOOL_SPECS,
    AgentSession,
    KnowledgeResult,
    search_knowledge_base,
    specs_for,
)
from rag_assistant.config import check_index_owner, load_stage
from rag_assistant.retrieval.freshness import (
    FOREVER,
    Validity,
    combine,
    freshness_filter,
    in_force_ids,
    resolve_as_of,
    rfc3339,
    validity_map,
)
from rag_assistant.schemas import DocMetadata

REFERENCE = date(2026, 11, 1)
UK = ("returns-uk-2025-print", "returns-uk-2026", "returns-uk-2026-print", "returns-uk-2027")


def uk_in_force(validity: dict[str, Validity], day: date) -> set[str]:
    """The UK returns policies in force on ``day``."""
    return {d for d in in_force_ids(validity, day) if d.startswith("returns-uk")}


@pytest.fixture(scope="module")
def validity(docs: dict[str, DocMetadata]) -> dict[str, Validity]:
    """Every generated document's validity window."""
    return validity_map(docs.values())


def test_the_reference_date_is_the_business_rules_one() -> None:
    """Freshness and the agent's tools use the same fixed day."""
    assert load_business_rules().reference_date == REFERENCE


def test_windows_come_from_the_successor(validity: dict[str, Validity]) -> None:
    """A version ends on its successor's first day; the newest never ends."""
    assert validity["returns-uk-2025-print"] == Validity(date(2025, 1, 1), date(2026, 4, 1))
    assert validity["returns-uk-2026"] == Validity(date(2026, 4, 1), date(2027, 1, 1))
    assert validity["returns-uk-2026-print"] == validity["returns-uk-2026"]
    assert validity["returns-uk-2027"] == Validity(date(2027, 1, 1), FOREVER)
    assert validity["returns-us-2026"].valid_until == FOREVER


def test_on_the_reference_date_only_2026_is_in_force(validity: dict[str, Validity]) -> None:
    """Superseded 2025 and not-yet-in-force 2027 are both out on 2026-11-01."""
    assert uk_in_force(validity, REFERENCE) == {"returns-uk-2026", "returns-uk-2026-print"}
    assert validity["returns-uk-2025-print"].status(REFERENCE) == "superseded"
    assert validity["returns-uk-2026"].status(REFERENCE) == "in_force"
    assert validity["returns-uk-2027"].status(REFERENCE) == "not_yet_in_force"


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2025, 1, 1), {"returns-uk-2025-print"}),  # first day of 2025
        (date(2026, 3, 31), {"returns-uk-2025-print"}),  # last day of 2025
        (date(2026, 4, 1), {"returns-uk-2026", "returns-uk-2026-print"}),  # first day of 2026
        (date(2026, 12, 31), {"returns-uk-2026", "returns-uk-2026-print"}),  # last day of 2026
        (date(2027, 1, 1), {"returns-uk-2027", "returns-uk-2027-print"}),  # first day of 2027
        (date(2024, 12, 31), set()),  # before any UK policy
    ],
)
def test_boundary_days(validity: dict[str, Validity], day: date, expected: set[str]) -> None:
    """Exactly one UK version (with its print twin) is in force on each boundary day."""
    assert uk_in_force(validity, day) == expected


def test_every_document_without_a_successor_is_in_force_today(
    validity: dict[str, Validity], docs: dict[str, DocMetadata]
) -> None:
    """Only the superseded 2025 policy and the future 2027 policy are filtered out today."""
    out = set(docs) - in_force_ids(validity, REFERENCE)
    assert out == {"returns-uk-2025-print", "returns-uk-2027", "returns-uk-2027-print"}


@pytest.mark.parametrize(
    ("requested", "day", "clamped"),
    [
        (None, REFERENCE, False),  # no order: today's policies
        (date(2026, 3, 15), date(2026, 3, 15), False),  # an order from March 2026
        (REFERENCE, REFERENCE, False),
        (date(2027, 2, 1), REFERENCE, True),  # a future date can't reach 2027
    ],
)
def test_as_of_is_never_after_the_reference_date(
    requested: date | None, day: date, clamped: bool
) -> None:
    """The search date is the order date, or today; a future date is moved back."""
    resolved = resolve_as_of(requested, REFERENCE)
    assert (resolved.day, resolved.clamped) == (day, clamped)


@pytest.mark.parametrize(
    ("ordered", "policy"),
    [
        (date(2026, 3, 15), "returns-uk-2025-print"),  # dev case: ordered before April 2026
        (date(2026, 4, 1), "returns-uk-2026"),  # dev case: ordered on the change day
        (date(2026, 9, 20), "returns-uk-2026"),  # dev case: ordered after it
    ],
)
def test_an_order_date_selects_the_policy_in_force_then(
    validity: dict[str, Validity], ordered: date, policy: str
) -> None:
    """The policy that applied when the order was placed (dev cases, not g110)."""
    day = resolve_as_of(ordered, REFERENCE).day
    assert policy in uk_in_force(validity, day)


def test_freshness_filter_checks_both_dates() -> None:
    """valid_from <= day and valid_until > day, combined with the region filter."""
    built = freshness_filter(REFERENCE)
    midnight = datetime(2026, 11, 1, tzinfo=UTC)
    parts = [(f.target, f.operator.value, f.value) for f in built.filters]  # type: ignore[attr-defined]
    assert parts == [
        ("valid_from", "LessThanEqual", midnight),
        ("valid_until", "GreaterThan", midnight),
    ]
    assert combine([None, None]) is None
    assert combine([None, built]) is built
    assert rfc3339(REFERENCE) == "2026-11-01T00:00:00Z"


# ------------------------------------------------------------------ the agent's tool


def _session(seen: list) -> AgentSession:
    """A freshness session whose knowledge function records how it was called."""

    def knowledge(question: str, as_of: date | None = None) -> KnowledgeResult:
        seen.append((question, as_of))
        return KnowledgeResult(True, "answer", [])

    rules = load_business_rules()
    return AgentSession(None, None, rules, {}, knowledge, freshness=True)  # type: ignore[arg-type]


def test_the_knowledge_tool_passes_an_order_date() -> None:
    """as_of reaches the pipeline, and the result says which date's policies were used."""
    seen: list = []
    result = search_knowledge_base(_session(seen), "Can I return it?", date(2026, 3, 15))
    assert seen == [("Can I return it?", date(2026, 3, 15))]
    assert result["policies_as_of"] == "2026-03-15"
    assert "date_note" not in result


def test_the_knowledge_tool_clamps_a_future_date() -> None:
    """A date after today is replaced with today, and the model is told so."""
    seen: list = []
    result = search_knowledge_base(_session(seen), "What changes?", date(2027, 6, 1))
    assert seen == [("What changes?", REFERENCE)]
    assert result["policies_as_of"] == REFERENCE.isoformat()
    assert "future date" in result["date_note"]


def test_without_a_date_the_knowledge_tool_is_unchanged() -> None:
    """No as_of: the call and the result are exactly v10's."""
    seen: list = []
    result = search_knowledge_base(_session(seen), "Opened earbuds?")
    assert seen == [("Opened earbuds?", None)]
    assert "policies_as_of" not in result


def test_only_v11_offers_as_of() -> None:
    """v8-v10 keep the exact tool schema they were evaluated with."""
    assert "as_of" not in APPROVAL_TOOL_SPECS["search_knowledge_base"][0].model_fields
    assert (
        "as_of" in specs_for(approval=True, freshness=True)["search_knowledge_base"][0].model_fields
    )
    assert load_stage("v11").freshness and not load_stage("v10").freshness


def test_freshness_needs_a_freshness_built_index() -> None:
    """freshness writes validity at ingestion: a reused index must come from a freshness
    stage (Session 15: v12 reuses Chunks_v11; v7's index has no validity dates)."""
    v11 = load_stage("v11")
    reusing_v7 = v11.model_validate({**v11.model_dump(), "name": "v11x", "index": "Chunks_v7"})
    with pytest.raises(ValueError, match="freshness"):
        check_index_owner(reusing_v7)
    assert v11.audience_collections == {
        "public": "Chunks_v11_public",
        "internal": "Chunks_v11_internal",
    }


def test_forever_fits_weaviates_date_range() -> None:
    """Weaviate's DATE is int64 nanoseconds since 1970 (ends in 2262): FOREVER must fit."""
    nanoseconds = datetime(FOREVER.year, FOREVER.month, FOREVER.day, tzinfo=UTC).timestamp() * 1e9
    assert nanoseconds < 2**63 - 1
