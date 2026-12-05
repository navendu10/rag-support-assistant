"""Retrieval checks without an LLM (Sessions 13 and 14): recall, leaks, freshness, index.

Every golden question is searched with a stored rewrite (v7's: the knowledge tool of
v8-v11 runs v7's rewriter), as its own user, with that role's Weaviate key, and the
top ``recall_k`` (5) chunks are scored:

- **recall@5**: an expected document among the chunks' documents (a merged chunk counts
  for every source it lists);
- **leaks**: an internal chunk reaching a customer's ranked results or candidates;
- **stale_in_top5** (Session 14): questions whose top 5 holds a chunk of a document not
  in force on the reference date: superseded (``returns-uk-2025-print``) or not yet in
  force (``returns-uk-2027``);
- **duplicates_in_top5** (Session 14): questions whose top 5 holds the same text twice
  (whitespace-normalised), which wastes a slot.

``index_misses`` is the vector-index self-check: every chunk must be found by its own
vector (Session 13 found 39 of 156 missing after a Weaviate restart). Used by the CI gate
(``scripts/retrieval_gate.py``), ``scripts/freshness_metrics.py`` and
``scripts/ingest.py --changed``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date

from rag_assistant.config import Settings, StageConfig
from rag_assistant.eval.gate import leaks_for
from rag_assistant.eval.runner import load_rows, output_dir
from rag_assistant.graph.handoff import MemoryTicketStore
from rag_assistant.ingestion.freshness import normalise
from rag_assistant.ingestion.pipeline import load_documents
from rag_assistant.ingestion.store import connect_admin
from rag_assistant.llm import transport_stats
from rag_assistant.pipeline import Pipeline
from rag_assistant.retrieval.freshness import Validity, validity_map
from rag_assistant.retrieval.vector import RetrievedChunk
from rag_assistant.schemas import load_golden, load_users


@dataclass(frozen=True)
class RetrievalCheck:
    """What one stage's retrieval check measured (lists hold "gid: detail")."""

    stage: str
    recall_hits: int
    questions: int
    searched: int
    misses: list[str] = field(default_factory=list)
    leaks: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # "g016: returns-uk-2025-print#1 superseded"
    duplicates: list[str] = field(default_factory=list)  # "g016: returns-uk-2026#2 = ...-print#2"
    llm_requests: int = 0

    @property
    def stale_questions(self) -> int:
        """Questions with at least one stale or future chunk in the top 5."""
        return len({s.split(":")[0] for s in self.stale})

    @property
    def duplicate_questions(self) -> int:
        """Questions with at least one repeated text in the top 5."""
        return len({d.split(":")[0] for d in self.duplicates})

    def to_dict(self) -> dict:
        """JSON-ready, with the per-question counts."""
        return {
            **asdict(self),
            "stale_questions": self.stale_questions,
            "duplicate_questions": self.duplicate_questions,
        }


def stale_chunks(
    item_id: str, chunks: Sequence[RetrievedChunk], validity: dict[str, Validity], day: date
) -> list[str]:
    """Chunks whose document isn't in force on ``day`` (with why)."""
    found = []
    for c in chunks:
        window = validity.get(c.doc_id)
        if window is not None and not window.in_force(day):
            found.append(f"{item_id}: {c.doc_id}#{c.chunk_index} {window.status(day)}")
    return found


def duplicate_chunks(item_id: str, chunks: Sequence[RetrievedChunk]) -> list[str]:
    """Pairs of chunks in ``chunks`` with the same whitespace-normalised text."""
    seen: dict[str, RetrievedChunk] = {}
    found = []
    for c in chunks:
        key = normalise(c.text)
        if key in seen:
            first = seen[key]
            found.append(
                f"{item_id}: {first.doc_id}#{first.chunk_index} = {c.doc_id}#{c.chunk_index}"
            )
        else:
            seen[key] = c
    return found


def llm_requests(settings: Settings) -> int:
    """HTTP requests made to the LLM provider in this process (must stay 0)."""
    models = {
        settings.llm.small_model,
        settings.llm.large_model,
        settings.llm.judge_model,
        settings.llm.generation_model,
    }
    return sum(transport_stats(m).requests for m in models)


def check_retrieval(
    stage: StageConfig,
    settings: Settings,
    rewrites_from: StageConfig,
    reference: date,
) -> RetrievalCheck:
    """Search every golden question with ``rewrites_from``'s stored rewrites, as its user."""
    items = {i.id: i for i in load_golden(settings.paths.resolve(settings.paths.golden_file))}
    users = {u.user_id: u for u in load_users(settings.paths.resolve(settings.paths.users_file))}
    validity = validity_map(load_documents(settings.paths.resolve(settings.paths.generated_dir)))
    k = settings.eval.recall_k
    hits = questions = searched = 0
    misses: list[str] = []
    leaks: list[str] = []
    stale: list[str] = []
    duplicates: list[str] = []
    with Pipeline.from_stage(stage, settings, tickets=MemoryTicketStore()) as pipeline:
        for row in load_rows(output_dir(settings, rewrites_from, False)):
            rewrite, user = row.rewrite, users[row.user_id]
            if rewrite is None:
                continue
            searched += 1
            found = pipeline.retrieve_ranked(
                rewrite.search_query,
                k,
                rerank_query=rewrite.standalone_question,
                extra_codes=rewrite.product_codes,
                regions=pipeline.regions_for(user),
                user=user,
            )
            top = found.ranked[:k]
            leaks += leaks_for(row.id, user.user_id, user.role, [*found.ranked, *found.candidates])
            stale += stale_chunks(row.id, top, validity, reference)
            duplicates += duplicate_chunks(row.id, top)
            expected = set(items[row.id].expected_doc_ids)
            if expected:
                questions += 1
                hit = bool(expected & {d for c in top for d in c.doc_ids})
                hits += hit
                if not hit:
                    misses.append(row.id)
    return RetrievalCheck(
        stage.name,
        hits,
        questions,
        searched,
        misses,
        sorted(set(leaks)),
        stale,
        duplicates,
        llm_requests(settings),
    )


def _vector_of(obj: object) -> list[float]:
    """An object's default vector (the client returns a dict of named vectors)."""
    vector = obj.vector  # type: ignore[attr-defined]
    return vector.get("default") if isinstance(vector, dict) else vector


def index_misses(settings: Settings, collections: Sequence[str]) -> list[str]:
    """Collections where some chunk isn't found by its own vector (admin key).

    Identical chunks (v7 keeps print twins, and the 2026 and 2027 UK policies share
    sections) have identical vectors and tie at distance 0, so each query asks for as many
    results as the chunk has identical twins, plus two: a tie can't hide a chunk, but one
    missing from the index still is.
    """
    with connect_admin(settings) as client:
        return index_misses_with(client, collections)


def index_misses_with(client: object, collections: Sequence[str]) -> list[str]:
    """``index_misses`` on an open client: any key that may read ``collections``.

    The API's health check (Session 16) uses the agent role's key, never the admin key.
    """
    found = []
    for name in collections:
        col = client.collections.get(name)  # type: ignore[attr-defined]
        objects = [
            (obj.uuid, _vector_of(obj))
            for obj in col.iterator(include_vector=True, return_properties=[])
        ]
        twins = Counter(tuple(round(x, 6) for x in vector) for _, vector in objects)
        missing = 0
        for uuid, vector in objects:
            limit = twins[tuple(round(x, 6) for x in vector)] + 2
            hits = col.query.near_vector(near_vector=vector, limit=limit).objects
            missing += not any(h.uuid == uuid for h in hits)
        if missing:
            found.append(f"{name}: {missing}/{len(objects)} chunks not found by their own vector")
    return found


def collection_sizes(settings: Settings, collections: Sequence[str]) -> dict[str, int]:
    """Objects per collection (admin key)."""
    with connect_admin(settings) as client:
        return {
            name: client.collections.get(name).aggregate.over_all(total_count=True).total_count or 0
            for name in collections
        }


def stale_summary(check: RetrievalCheck) -> Counter:
    """How many stale chunks of each kind (superseded, not yet in force)."""
    return Counter(s.rsplit(" ", 1)[-1] for s in check.stale)
