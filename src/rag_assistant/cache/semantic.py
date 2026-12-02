"""The semantic cache (Session 15): reuse a knowledge-route answer for a paraphrase.

**Only knowledge-route answers** are ever offered to the cache (``routing/pipeline.py``);
agent answers depend on the customer's orders and actions, and are never stored.

**What may be stored** (``unstorable`` gives the reason when not):

- a final answer the model wrote (no fixed message, fallback or handoff);
- the output guard passed it **first time** (a regenerated answer is not stored);
- it cites at least one source, and no internal chunk was removed for a customer;
- the customer's message has no instruction-like phrase (the injection screen's
  patterns), so a planted line can't be stored for the next person.

**What may be reused** (``lookup``): a stored answer whose scope, product codes and
literal tokens match exactly (``cache/keys.py``), and whose rewritten question's
FastEmbed embedding has cosine similarity at least ``threshold`` with this one. The
threshold is chosen on ``data/golden/cache_cases.jsonl``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from rag_assistant.cache.keys import CacheScope, literal_tokens, product_codes
from rag_assistant.cache.store import CacheStore
from rag_assistant.generation.grounded import Source
from rag_assistant.schemas import Product
from rag_assistant.tracing.spans import span

Embed = Callable[[str], list[float]]


@dataclass(frozen=True)
class CacheLookup:
    """A lookup's outcome: ``hit`` (with the stored answer) or ``miss``."""

    status: str
    similarity: float | None = None
    matched_question: str | None = None
    answer: dict | None = None

    @property
    def hit(self) -> bool:
        """Whether a stored answer can be reused."""
        return self.status == "hit"


def answer_record(answer: object) -> dict:
    """What is stored for a pipeline ``Answer``: its text and cited sources."""
    return {
        "text": answer.text,  # type: ignore[attr-defined]
        "model_text": answer.model_text,  # type: ignore[attr-defined]
        "sources": [asdict(s) for s in answer.sources],  # type: ignore[attr-defined]
    }


def sources_of(record: dict) -> list[Source]:
    """The cited sources of a stored answer."""
    return [Source(**s) for s in record.get("sources", [])]


class SemanticCache:
    """Lookups and writes for knowledge-route answers."""

    def __init__(
        self,
        store: CacheStore,
        embed: Embed,
        threshold: float,
        catalogue: Sequence[Product] = (),
        injection_patterns: Sequence[re.Pattern[str]] = (),
    ) -> None:
        """``embed`` turns a rewritten question into a vector (FastEmbed in production)."""
        self.store = store
        self._embed = embed
        self.threshold = threshold
        self._catalogue = list(catalogue)
        self._patterns = list(injection_patterns)

    def _exact(self, standalone: str, codes: Sequence[str]) -> tuple[tuple, tuple]:
        """The product codes and literal tokens that must match exactly."""
        return product_codes(codes), literal_tokens(standalone, self._catalogue)

    def lookup(self, scope: CacheScope, standalone: str, codes: Sequence[str]) -> CacheLookup:
        """The stored answer for this rewritten question, if one is close enough."""
        with span("cache.lookup", "CHAIN", **{"input.value": standalone}) as sp:
            exact_codes, literals = self._exact(standalone, codes)
            match = self.store.best(scope.key(), exact_codes, literals, self._embed(standalone))
            hit = match is not None and match.similarity >= self.threshold
            result = (
                CacheLookup("hit", match.similarity, match.question, match.answer)
                if hit and match is not None
                else CacheLookup("miss", None if match is None else match.similarity)
            )
            sp.set_attribute("cache.status", result.status)
            if result.similarity is not None:
                sp.set_attribute("cache.similarity", round(result.similarity, 4))
            sp.set_attribute("cache.threshold", self.threshold)
        return result

    def unstorable(self, message: str, answer: object) -> str | None:
        """Why ``answer`` must not be stored (None: it may be)."""
        path = getattr(answer, "path", None)
        if path is None:
            return "no corrective-flow path"
        if path.handoff_reason is not None:
            return f"handoff ({path.handoff_reason})"
        if getattr(answer, "model_text", None) is None:
            return "a fixed message, not a model answer"
        if path.guard_triggered:
            return "the output guard objected (even if the regeneration passed)"
        if not getattr(answer, "sources", None):
            return "no cited source"
        if getattr(answer, "security_events", 0):
            return "a security event"
        if any(p.search(message) for p in self._patterns):
            return "the message has an instruction-like phrase"
        return None

    def save(
        self, scope: CacheScope, standalone: str, codes: Sequence[str], answer: object
    ) -> None:
        """Store a storable answer (check ``unstorable`` first)."""
        exact_codes, literals = self._exact(standalone, codes)
        self.store.put(
            scope.key(),
            exact_codes,
            literals,
            standalone,
            self._embed(standalone),
            answer_record(answer),
        )
