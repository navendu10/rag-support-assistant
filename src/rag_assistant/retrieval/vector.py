"""Vector-only retrieval (v0): embed the raw message and run ``near_vector``.

Chunk metadata comes back with each result so the evaluator can inspect it, but
it is never used to filter or re-rank results in v0.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from weaviate.classes.query import MetadataQuery
from weaviate.collections import Collection
from weaviate.collections.classes.filters import _Filters

from rag_assistant.embeddings import Embedder
from rag_assistant.retrieval.ordering import order_chunks, search_limit
from rag_assistant.security.sanitize import trust_for


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk returned by search with its score, higher is better.

    Vector search scores 1 - cosine distance; hybrid search uses Weaviate's fused score.
    Reranked chunks also carry the cross-encoder's raw logit and its sigmoid (0-1).
    """

    text: str
    doc_id: str
    title: str
    chunk_index: int
    audience: str
    region: str
    score: float
    section: str = ""
    page: int | None = None
    rerank_logit: float | None = None
    rerank_score: float | None = None
    trust: str = "store"
    effective_date: str = ""  # ISO date of the source document (Session 13: tie-break)
    # Session 14 (freshness stages): every document this chunk's text came from, the
    # canonical one (``doc_id``) first. Empty elsewhere: the chunk is ``doc_id`` alone.
    sources: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Keep ``sources`` a tuple when rebuilt from JSON (the MCP structured result)."""
        if not isinstance(self.sources, tuple):
            object.__setattr__(self, "sources", tuple(self.sources))

    @property
    def doc_ids(self) -> tuple[str, ...]:
        """Every document this chunk stands for: its sources, or just ``doc_id``."""
        return self.sources or (self.doc_id,)


class VectorRetriever:
    """Nearest-neighbour search over one Weaviate collection."""

    def __init__(self, collection: Collection, embedder: Embedder) -> None:
        """Search ``collection`` using vectors from ``embedder``."""
        self._collection = collection
        self._embedder = embedder

    def search(
        self,
        query: str,
        k: int,
        *,
        extra_codes: Sequence[str] = (),
        filters: _Filters | None = None,
    ) -> list[RetrievedChunk]:
        """Return the ``k`` chunks closest to ``query``, best first.

        ``extra_codes`` is accepted for a uniform interface and ignored: vector search
        has no keyword side. ``filters`` is applied before ranking.
        """
        del extra_codes
        response = self._collection.query.near_vector(
            near_vector=self._embedder.embed_one(query),
            limit=search_limit(k),
            filters=filters,
            return_metadata=MetadataQuery(distance=True),
        )
        found = [
            to_chunk(obj.properties, 1.0 - _or_one(obj.metadata.distance))
            for obj in response.objects
        ]
        return order_chunks(found, k)


def _or_one(distance: float | None) -> float:
    """Treat a missing distance as the worst cosine distance (1.0)."""
    return 1.0 if distance is None else distance


def to_chunk(props: dict, score: float) -> RetrievedChunk:
    """Convert a Weaviate object's properties and score into a ``RetrievedChunk``.

    Collections built before Session 9 have no ``trust`` property; it is then derived
    from ``doc_type``, exactly as ingestion would set it.
    """
    return RetrievedChunk(
        text=str(props["text"]),
        doc_id=str(props["doc_id"]),
        title=str(props["title"]),
        chunk_index=int(props["chunk_index"]),
        audience=str(props["audience"]),
        region=str(props["region"]),
        score=score,
        section=str(props.get("section") or ""),
        page=int(props["page"]) if props.get("page") is not None else None,
        trust=str(props.get("trust") or trust_for(props.get("doc_type"))),
        effective_date=str(props.get("effective_date") or ""),
        sources=tuple(props.get("sources") or ()),
    )
