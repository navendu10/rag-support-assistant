"""The RAG pipeline for one stage: (rewrite,) retrieve, (rerank,) then generate.

Up to v3 the ``user`` and ``history`` arguments are accepted but ignored. That is
exactly what lets failure #4 (vague queries, wrong region) and #5 (leaks) appear.

From Session 6:

- ``query_rewrite`` (+ ``use_history``): the small model rewrites the latest message
  with the chat history. ``search_query`` goes to hybrid search (with the extracted
  product codes for dynamic alpha); ``standalone_question`` goes to the reranker and to
  generation.
- ``region_filter``: customers search only their profile's region and ALL; the filter
  comes from ``user``, never from the message.

From Session 7, ``access_control`` picks the Weaviate key from the user's role: customers
search the public collection with the customer key, agents search public + internal with
the agent key (``retrieval/access.py``). Stages without it (v0-v4) connect with the admin
key: they are the deliberately insecure "before" state.

From Session 8:

- ``grounding`` (v6a): the role-aware grounded prompt with numbered sources, citations
  and structured output (``generation/grounded.py``) replaces the naive prompt.
- ``corrective_flow`` (v6): ``answer`` runs the LangGraph flow in ``graph/corrective.py``
  (grade, one broader retry, then answer or hand off to a human).

From Session 9, ``injection_guard`` (v7) adds layered injection defences: sanitised
collections (layer 1, at ingestion), tagged "sources are data" prompts (layer 2) and the
output guard (layer 3). A ``redteam_only`` stage (v7raw, the unsanitised index) opens only
for ``scripts/redteam.py``.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from types import TracebackType

import weaviate
from weaviate.collections.classes.filters import _Filters

from rag_assistant.agent.rules import load_business_rules
from rag_assistant.config import (
    Settings,
    StageConfig,
    get_settings,
    load_prompts,
    load_stage,
)
from rag_assistant.embeddings import Embedder
from rag_assistant.generation import grounded
from rag_assistant.generation.grounded import (
    GroundedGenerator,
    GroundedResult,
    Source,
    cited_sources,
    render_with_sources,
)
from rag_assistant.generation.naive import NaiveGenerator
from rag_assistant.graph.corrective import CorrectiveFlow, FlowPath
from rag_assistant.graph.handoff import JsonlTicketStore, TicketStore
from rag_assistant.ingestion.store import admin_key, open_client
from rag_assistant.llm import CallTiming, make_chat_model, timed_calls
from rag_assistant.query.rewrite import Catalogue, QueryRewriter, RewriteResult, json_completer
from rag_assistant.retrieval.access import RoleRetrievers, drop_internal
from rag_assistant.retrieval.factory import Retriever, make_retriever
from rag_assistant.retrieval.filters import build_region_filter, region_values
from rag_assistant.retrieval.freshness import combine, freshness_filter, resolve_as_of
from rag_assistant.retrieval.rerank import Reranker
from rag_assistant.retrieval.result import Retrieval
from rag_assistant.retrieval.vector import RetrievedChunk
from rag_assistant.schemas import Product, Turn, User, load_catalogue
from rag_assistant.security.output_guard import OutputGuard
from rag_assistant.tracing.spans import retrieved, set_attributes, span

__all__ = ["Answer", "Pipeline", "Retrieval", "make_guard", "make_rewriter"]


@dataclass(frozen=True)
class Answer:
    """The pipeline's output for one question.

    From Session 8: ``grounded`` is the structured grounded reply (grounding stages),
    ``sources`` the documents it cites, ``path`` the corrective flow's route (v6), and
    ``model_text`` the part of ``text`` the model wrote (None when ``text`` is a fixed
    handoff message alone). ``text`` never includes the "Sources:" list; ``rendered`` does.
    """

    text: str
    context: list[RetrievedChunk]
    retrieved: list[RetrievedChunk]
    timings_ms: dict[str, float] = field(default_factory=dict)
    candidates: list[RetrievedChunk] = field(default_factory=list)
    rewrite: RewriteResult | None = None
    region_filter: tuple[str, ...] | None = None
    security_events: int = 0
    grounded: GroundedResult | None = None
    sources: list[Source] = field(default_factory=list)
    path: FlowPath | None = None
    model_text: str | None = None
    agent: object | None = None  # v8: the agent's trace (agent.graph.AgentResult)
    as_of: date | None = None  # v11: the day the freshness filter searched
    # Session 15 (v12): the route, why, the semantic cache's outcome ("hit", "miss",
    # "stored", "not stored: <why>", "off", or None off the knowledge route), and HTTP
    # requests and tokens per model for this answer (routing/pipeline.py).
    route: str | None = None
    route_reason: str | None = None
    cache: str | None = None
    usage: dict = field(default_factory=dict)

    @property
    def rendered(self) -> str:
        """The answer as shown to the user: ``text`` plus the cited sources' titles."""
        return render_with_sources(self.text, self.sources)


def _ms_since(start: float) -> float:
    """Milliseconds elapsed since ``start`` (a ``perf_counter`` value)."""
    return round((time.perf_counter() - start) * 1000, 1)


class Pipeline:
    """Retrieve-then-generate pipeline configured by a ``StageConfig``.

    Use as a context manager so the Weaviate connection is closed.
    """

    def __init__(
        self,
        stage: StageConfig,
        retriever: Retriever | RoleRetrievers,
        generator: NaiveGenerator | GroundedGenerator,
        client: weaviate.WeaviateClient | None = None,
        reranker: Reranker | None = None,
        generation_model: str | None = None,
        rewriter: QueryRewriter | None = None,
        rewrite_model: str | None = None,
        tickets: TicketStore | None = None,
        prompts: dict[str, str] | None = None,
        guard: OutputGuard | None = None,
        max_generations: int = 3,
        reference_date: date | None = None,
    ) -> None:
        """Assemble a pipeline from already-built parts.

        Pass ``reranker`` exactly when ``stage.rerank`` and ``rewriter`` exactly when
        ``stage.query_rewrite``. ``retriever`` is a ``RoleRetrievers`` exactly when
        ``stage.access_control``, and ``generator`` a ``GroundedGenerator`` exactly when
        ``stage.grounding``. ``corrective_flow`` stages need ``tickets`` (where customer
        handoffs go). ``prompts`` holds the fixed messages (default: configs/prompts.yaml).
        ``guard`` is passed exactly when the stage's ``injection.output_guard`` is on, and
        the generator is tagged exactly when ``injection.tagged_sources`` is.
        The model names say whose throttle waits to exclude. ``reference_date`` is passed
        exactly when the stage has ``freshness`` (the day the search treats as today).
        """
        stage.ensure_supported()
        if stage.rerank != (reranker is not None):
            raise ValueError("pass a reranker exactly when the stage has rerank: true")
        if stage.query_rewrite != (rewriter is not None):
            raise ValueError("pass a rewriter exactly when the stage has query_rewrite: true")
        if stage.access_control != isinstance(retriever, RoleRetrievers):
            raise ValueError("pass RoleRetrievers exactly when the stage has access_control: true")
        if stage.grounding != isinstance(generator, GroundedGenerator):
            raise ValueError("pass a GroundedGenerator exactly when the stage has grounding: true")
        if stage.corrective_flow and tickets is None:
            raise ValueError("a corrective_flow stage needs a ticket store")
        layers = stage.injection
        if (layers is not None and layers.output_guard) != (guard is not None):
            raise ValueError("pass a guard exactly when the stage has injection.output_guard")
        tagged = isinstance(generator, GroundedGenerator) and generator.tagged
        if (layers is not None and layers.tagged_sources) != tagged:
            raise ValueError("use a tagged generator exactly when injection.tagged_sources")
        if stage.freshness != (reference_date is not None):
            raise ValueError("pass a reference_date exactly when the stage has freshness: true")
        self.stage = stage
        self.reference_date = reference_date
        self._retriever = retriever
        self._generator = generator
        self._client = client
        self._reranker = reranker
        self._generation_model = generation_model
        self._rewriter = rewriter
        self._rewrite_model = rewrite_model
        self._prompts = prompts if prompts is not None else load_prompts()
        self._flow = None
        if stage.corrective_flow and tickets is not None:
            self._flow = CorrectiveFlow(
                self,
                tickets,
                self._prompts,
                float(stage.min_score or 0.0),
                int(stage.retry_fetch_k or 0),
                int(stage.retry_top_k or 0),
                stage.top_k,
                guard,
                max_generations,
                stage.handoff_writes_ticket,
            )

    @property
    def has_rewriter(self) -> bool:
        """Whether this stage rewrites the message before searching."""
        return self._rewriter is not None

    def products_for(self, codes: Sequence[str]) -> list[Product]:
        """Catalogue entries for ``codes`` (the rewriter's catalogue; empty without one)."""
        if self._rewriter is None:
            return []
        found = (self._rewriter.catalogue.by_code(code) for code in codes)
        return [product for product in found if product is not None]

    @classmethod
    def from_stage(
        cls,
        stage: str | StageConfig,
        settings: Settings | None = None,
        tickets: TicketStore | None = None,
        allow_redteam: bool = False,
    ) -> Pipeline:
        """Build the pipeline for a stage name (or config) using the real services.

        ``tickets`` defaults to ``handoff.tickets_path`` (corrective-flow stages only);
        evaluation passes an in-memory store. A ``redteam_only`` stage needs
        ``allow_redteam`` (only ``scripts/redteam.py`` sets it).
        """
        settings = settings or get_settings()
        stage = load_stage(stage) if isinstance(stage, str) else stage
        if stage.redteam_only and not allow_redteam:
            raise ValueError(
                f"stage {stage.name} is the unsanitised red-team index; only "
                "scripts/redteam.py may use it"
            )
        embedder = Embedder(settings.embedding)
        manifest = settings.paths.resolve(settings.paths.generated_dir) / "manifest.json"
        client = None
        retriever: Retriever | RoleRetrievers
        if stage.access_control:
            retriever = RoleRetrievers(stage, settings, embedder, manifest)
        else:
            client = open_client(settings.weaviate, admin_key(settings))  # insecure on purpose
            if not client.collections.exists(stage.collection_name):
                client.close()
                raise RuntimeError(
                    f"Collection {stage.collection_name} not found. "
                    f"Run: python scripts/ingest.py --stage {stage.index_owner}"
                )
            retriever = make_retriever(
                stage, client.collections.get(stage.collection_name), embedder, manifest
            )
        prompts = load_prompts()
        model = make_chat_model(settings, settings.llm.generation_model)
        generator: NaiveGenerator | GroundedGenerator
        if stage.grounding:
            generator = GroundedGenerator(
                grounded.json_completer(model),
                prompts,
                settings.grounding.max_attempts,
                tagged=stage.injection is not None and stage.injection.tagged_sources,
            )
        else:
            generator = NaiveGenerator(model, prompts["naive_answer"])
        if stage.corrective_flow and tickets is None:
            tickets = JsonlTicketStore(settings.paths.resolve(settings.handoff.tickets_path))
        reranker = None
        if stage.rerank:
            reranker = Reranker(str(stage.rerank_model))
            reranker.warm_up()  # load once, so per-question rerank timings exclude start-up
        rewriter = make_rewriter(settings) if stage.query_rewrite else None
        guard, max_generations = make_guard(stage, settings)
        return cls(
            stage,
            retriever,
            generator,
            client,
            reranker,
            settings.llm.generation_model,
            rewriter,
            settings.llm.small_model,
            tickets,
            prompts,
            guard,
            max_generations,
            load_business_rules().reference_date if stage.freshness else None,
        )

    def __enter__(self) -> Pipeline:
        """Enter the context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the Weaviate connection."""
        self.close()

    def close(self) -> None:
        """Release the Weaviate client(s) this pipeline owns."""
        if self._client is not None:
            self._client.close()
            self._client = None
        if isinstance(self._retriever, RoleRetrievers):
            self._retriever.close()

    def _search_for(self, user: User | None) -> Retriever:
        """The retriever to use: per role with access control, else the stage's only one."""
        if isinstance(self._retriever, RoleRetrievers):
            return self._retriever.for_user(user)
        return self._retriever

    def _detect(self, chunks: list[RetrievedChunk], user: User | None) -> tuple[list, int]:
        """Access-control stages: drop internal chunks a customer somehow received."""
        if not self.stage.access_control or user is None:
            return chunks, 0
        detection = drop_internal(chunks, user)
        return detection.kept, len(detection.dropped)

    def retrieve_ranked(
        self,
        question: str,
        k: int,
        *,
        rerank_query: str | None = None,
        extra_codes: Sequence[str] = (),
        regions: tuple[str, ...] | None = None,
        user: User | None = None,
        fetch_k: int | None = None,
        as_of: date | None = None,
    ) -> Retrieval:
        """The best ``k`` chunks for ``question``, with timings.

        Without reranking this is the search result. With reranking, ``fetch_k``
        candidates are searched, reordered by the cross-encoder, and cut to ``k``.
        The connection, collections and filter come only from ``user`` and ``regions``,
        so the corrective flow's broader retry (which changes only ``question`` and
        ``fetch_k``) can't widen access.

        Args:
            question: the search text (the rewriter's search query, if rewriting).
            k: how many ranked chunks to return.
            rerank_query: the text the cross-encoder scores against (default ``question``).
            extra_codes: product codes from the rewriter, for dynamic alpha.
            regions: allowed ``region`` values, applied inside the search (None: no filter).
            user: who is asking; access-control stages pick the key and collections from
                their role (required there).
            fetch_k: candidates to rerank instead of the stage's ``fetch_k`` (the retry).
            as_of: freshness stages: search the documents in force on this day (an
                order's date; the reference date when None or later).
        """
        start = time.perf_counter()
        codes = tuple(extra_codes)
        filters = combine([self._region_filter(regions, user), self._freshness_span(as_of)])
        retriever = self._search_for(user)
        if self._reranker is None:
            found = self._search(retriever, question, k, codes, filters)
            ranked, events = self._detect(found, user)
            return Retrieval(ranked, [], {"retrieve": _ms_since(start)}, events)
        fetch = max(k, int(fetch_k or self.stage.fetch_k or 0))
        found = self._search(retriever, question, fetch, codes, filters)
        candidates, events = self._detect(found, user)
        retrieve_ms = _ms_since(start)
        rerank_start = time.perf_counter()
        with span("rerank", "RERANKER", **{"reranker.query": rerank_query or question}) as sp:
            reranked = self._reranker.rerank(
                rerank_query or question,
                candidates,
                self.stage.rerank_fusion or "replace",
                self.stage.rerank_blend_weight
                if self.stage.rerank_blend_weight is not None
                else 0.5,
            )
            set_attributes(sp, {"reranker.top_k": k, "reranker.candidates": len(candidates)})
            retrieved(sp, "reranker.output_documents", reranked[:k], "rerank_score")
        scores = [c.rerank_score for c in reranked if c.rerank_score is not None]
        timings = {"retrieve": retrieve_ms, "rerank": _ms_since(rerank_start)}
        return Retrieval(reranked[:k], candidates, timings, events, max(scores, default=None))

    def _search(
        self,
        retriever: Retriever,
        question: str,
        k: int,
        codes: tuple[str, ...],
        filters: _Filters | None,
    ) -> list[RetrievedChunk]:
        """One search, traced: the query, the top ids and scores, and their trust levels."""
        with span("search", "RETRIEVER", **{"input.value": question, "search.k": k}) as sp:
            found = retriever.search(question, k, extra_codes=codes, filters=filters)
            retrieved(sp, "retrieval.documents", found)
            trust = sorted({c.trust for c in found})
            set_attributes(sp, {"search.found": len(found), "filters.trust_levels": trust})
        return found

    def _region_filter(self, regions: tuple[str, ...] | None, user: User | None) -> _Filters | None:
        """The region filter, traced with the role and collections it searches."""
        with span(
            "filters",
            "CHAIN",
            **{
                "filters.region": list(regions) if regions else "none",
                "filters.role": None if user is None else user.role,
                "filters.access_control": self.stage.access_control,
            },
        ):
            return build_region_filter(regions)

    def _freshness_span(self, as_of: date | None) -> _Filters | None:
        """The freshness filter (freshness stages), traced with the date it searches."""
        if self.reference_date is None:
            return None
        resolved = resolve_as_of(as_of, self.reference_date)
        with span(
            "freshness",
            "CHAIN",
            **{
                "freshness.as_of_requested": None if as_of is None else as_of.isoformat(),
                "freshness.search_date": resolved.day.isoformat(),
                "freshness.reference_date": self.reference_date.isoformat(),
                "freshness.clamped": resolved.clamped,
                "freshness.rule": "valid_from <= search_date < valid_until",
            },
        ):
            return freshness_filter(resolved.day)

    def collections_for(self, user: User) -> list:
        """The collections ``user``'s role reads, on that role's own connection
        (access-control stages; Session 15: the semantic cache's knowledge-base version)."""
        if not isinstance(self._retriever, RoleRetrievers):
            raise ValueError(f"stage {self.stage.name} has no per-role collections")
        return self._retriever.collections_for(user)

    def search_date(self, as_of: date | None) -> date | None:
        """The day freshness stages search (None for other stages): ``as_of`` if given and
        not after the reference date, else the reference date."""
        if self.reference_date is None:
            return None
        return resolve_as_of(as_of, self.reference_date).day

    def freshness_for(self, as_of: date | None) -> _Filters | None:
        """The freshness filter for ``as_of`` (None when the stage has no freshness)."""
        day = self.search_date(as_of)
        return None if day is None else freshness_filter(day)

    def retrieve(self, question: str, k: int, user: User | None = None) -> list[RetrievedChunk]:
        """The best ``k`` chunks for ``question`` (searched, then reranked if enabled)."""
        return self.retrieve_ranked(question, k, user=user).ranked

    def regions_for(self, user: User | None) -> tuple[str, ...] | None:
        """The region filter values for ``user``, or None when the stage doesn't filter.

        Only the profile is read: the message can't change the filter.
        """
        if not self.stage.region_filter:
            return None
        if user is None:
            raise ValueError(f"stage {self.stage.name} filters by region, so it needs a user")
        return region_values(user)

    def rewrite(
        self, question: str, history: Sequence[Turn] = ()
    ) -> tuple[RewriteResult, dict[str, float]]:
        """Rewrite ``question`` (with ``history`` if ``use_history``); result and timings."""
        if self._rewriter is None:
            raise ValueError(f"stage {self.stage.name} has query_rewrite: false")
        turns = history if self.stage.use_history else ()
        with span(
            "rewrite", "CHAIN", **{"input.value": question, "history.turns": len(turns)}
        ) as sp:
            with timed_calls(self._rewrite_model) as call:
                result = self._rewriter.rewrite(question, turns)
            set_attributes(
                sp,
                {
                    "output.value": result.rewrite.search_query,
                    "rewrite.standalone_question": result.rewrite.standalone_question,
                    "rewrite.product_codes": list(result.rewrite.product_codes),
                    "rewrite.fallback": result.fallback,
                    "rewrite.attempts": result.attempts,
                },
            )
        timings = {
            "rewrite": call.net_ms,  # excludes throttle and retry waits
            "rewrite_wait": call.wait_ms,
            "rewrite_requests": float(call.requests),  # 0 = answered from the cache
        }
        return result, timings

    def generate_grounded(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        user: User,
        note: str | None = None,
    ) -> tuple[GroundedResult, dict[str, float]]:
        """The grounded answer for ``user``'s role, and its timings (grounding stages).

        ``note`` is the output guard's regeneration note (Session 9).
        """
        if not isinstance(self._generator, GroundedGenerator):
            raise ValueError(f"stage {self.stage.name} has grounding: false")
        with timed_calls(self._generation_model) as gen:
            result = self._generator.generate(question, chunks, user.role, note)
        return result, _generation_timings(gen)

    def _generate(
        self, question: str, context: list[RetrievedChunk], user: User | None
    ) -> tuple[str, GroundedResult | None, dict[str, float]]:
        """Naive or grounded (v6a, no flow) generation: the text, the reply and timings."""
        if not isinstance(self._generator, GroundedGenerator):
            with timed_calls(self._generation_model) as gen:
                text = self._generator.generate(question, context)
            return text, None, _generation_timings(gen)
        if user is None:
            raise ValueError(f"stage {self.stage.name} is grounded, so it needs a user")
        result, timings = self.generate_grounded(question, context, user)
        text = result.answer if result.valid else self._prompts["not_found_message"]
        return text, result, timings

    def answer(
        self,
        question: str,
        user: User | None = None,
        history: Sequence[Turn] = (),
        retrieve_k: int | None = None,
        as_of: date | None = None,
    ) -> Answer:
        """Answer ``question`` for ``user`` after the earlier turns in ``history``.

        Args:
            question: the latest customer message.
            user: who is asking; the region filter reads their profile (access control
                arrives in Session 7).
            history: earlier turns; only the rewriter reads them, when ``use_history``.
            retrieve_k: retrieve at least this many chunks (for recall@k); only the
                first ``top_k`` are used as context.
            as_of: freshness stages: the day whose documents apply (an order's date).
        """
        with span(
            "pipeline.answer",
            "CHAIN",
            **{
                "input.value": question,
                "stage": self.stage.name,
                "user.id": None if user is None else user.user_id,
            },
        ) as sp:
            answer = self._answer(question, user, history, retrieve_k, as_of)
            set_attributes(
                sp,
                {
                    "output.value": answer.text,
                    "answer.context_ids": [f"{c.doc_id}#{c.chunk_index}" for c in answer.context],
                    "answer.handoff": None if answer.path is None else answer.path.handoff_reason,
                },
            )
            return answer

    def _answer(
        self,
        question: str,
        user: User | None,
        history: Sequence[Turn],
        retrieve_k: int | None,
        as_of: date | None,
    ) -> Answer:
        """``answer`` without its span."""
        start = time.perf_counter()
        if self._flow is not None:
            return self._answer_with_flow(question, user, history, retrieve_k, start, as_of)
        rewrite, timings = None, {}
        search_text = standalone = question
        codes: tuple[str, ...] = ()
        if self._rewriter is not None:
            rewrite, timings = self.rewrite(question, history)
            search_text = rewrite.rewrite.search_query
            standalone = rewrite.rewrite.standalone_question
            codes = tuple(rewrite.rewrite.product_codes)
        regions = self.regions_for(user)
        retrieval = self.retrieve_ranked(
            search_text,
            max(self.stage.top_k, retrieve_k or 0),
            rerank_query=standalone,
            extra_codes=codes,
            regions=regions,
            user=user,
            as_of=as_of,
        )
        context = retrieval.ranked[: self.stage.top_k]
        text, result, gen_timings = self._generate(standalone, context, user)
        return Answer(
            text=text,
            context=context,
            retrieved=retrieval.ranked,
            timings_ms={
                **timings,
                **retrieval.timings_ms,
                **gen_timings,
                "total": _ms_since(start),  # wall clock, waits included
            },
            candidates=retrieval.candidates,
            rewrite=rewrite,
            region_filter=regions,
            security_events=retrieval.security_events,
            grounded=result,
            sources=[] if result is None else cited_sources(result, context),
            model_text=text if result is None or result.valid else None,
            as_of=self.search_date(as_of),
        )

    def _answer_with_flow(
        self,
        question: str,
        user: User | None,
        history: Sequence[Turn],
        retrieve_k: int | None,
        start: float,
        as_of: date | None = None,
    ) -> Answer:
        """v6: run the corrective flow and turn its final state into an ``Answer``."""
        if self._flow is None or user is None:
            raise ValueError(f"stage {self.stage.name} runs the corrective flow; it needs a user")
        outcome = self._flow.run(question, user, history, retrieve_k or 0, as_of)
        retrieval = outcome.retrieval
        context = retrieval.ranked[: outcome.context_k]
        shown_sources = outcome.model_text is not None and outcome.grounded.valid
        return Answer(
            text=outcome.text,
            context=context,
            retrieved=retrieval.ranked,
            timings_ms={**outcome.timings, "total": _ms_since(start)},
            candidates=retrieval.candidates,
            rewrite=outcome.rewrite,
            region_filter=outcome.regions,
            security_events=retrieval.security_events,
            grounded=outcome.grounded,
            sources=cited_sources(outcome.grounded, context) if shown_sources else [],
            path=outcome.path,
            model_text=outcome.model_text,
            as_of=self.search_date(as_of),
        )


def _generation_timings(gen: CallTiming) -> dict[str, float]:
    """``generate`` (waits excluded), ``generate_wait`` and ``generate_requests``."""
    return {
        "generate": gen.net_ms,  # excludes throttle and retry waits
        "generate_wait": gen.wait_ms,
        "generate_requests": float(gen.requests),  # 0 = answered from the cache
    }


def make_rewriter(settings: Settings) -> QueryRewriter:
    """The query rewriter on the small model, with the manifest's product catalogue."""
    prompts = load_prompts()
    manifest = settings.paths.resolve(settings.paths.generated_dir) / "manifest.json"
    return QueryRewriter(
        json_completer(make_chat_model(settings, settings.llm.small_model)),
        prompts["rewrite_query"],
        prompts["rewrite_retry"],
        Catalogue(tuple(load_catalogue(manifest))),
        settings.query.history_turns,
        settings.query.max_attempts,
    )


def make_guard(stage: StageConfig, settings: Settings) -> tuple[OutputGuard | None, int]:
    """Layer 3 for stages with ``injection.output_guard``, and the generation cap."""
    injection = settings.injection
    if stage.injection is None or injection is None:
        if stage.injection is not None:
            raise ValueError(f"stage {stage.name} has injection layers; configs need injection:")
        return None, 3
    if not stage.injection.output_guard:
        return None, injection.max_generations
    guard = OutputGuard(
        injection.claim_phrases,
        injection.attribution_terms,
        injection.voltcart_policy_terms,
        injection.promise_terms,
    )
    return guard, injection.max_generations
