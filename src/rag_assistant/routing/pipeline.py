"""v12 (Session 15): one entry point that routes each message, with the semantic cache.

``RoutedPipeline.answer`` has the same shape as ``Pipeline.answer`` and
``AgentPipeline.answer``, so ``evaluate.py``, ``evaluate_agent.py``, ``redteam.py``,
``chat.py`` and ``ask.py`` run v12 unchanged:

1. **Route** (``routing/router.py``). A thread with a draft waiting for approval always
   goes to the agent, so the approval step (supersede, approve, reject) is never skipped.
2. **knowledge**: the v11 pipeline directly, through the semantic cache if it is on:
   rewrite (the small model; the pipeline's own rewrite then comes from the LLM cache),
   look up, and on a miss answer and store the answer if it may be stored
   (``cache/semantic.py``).
3. **agent** / **agent_search_first**: the v11 agent (tools over MCP), the second with
   ``search_knowledge_base`` run by our code before the model's first step.

**Access never depends on the route.** Every route searches as the signed-in ``user``:
the knowledge pipeline and the agent's tools pick the Weaviate key, collections and region
filter from the profile, exactly as in v11. The router only returns a route name.

**Cost.** Each answer records HTTP requests and tokens per model (``Answer.usage``): this
process's calls plus those the MCP server reported for the agent's tool calls. Cached LLM
calls cost nothing and aren't counted.

**Uniform traces for the scorers.** A knowledge-route answer carries an ``AgentResult``
with one ``search_knowledge_base`` call, because that is what the knowledge route is (the
same pipeline that tool runs). The scenario scorer then reads every route alike.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from types import TracebackType

from openinference.instrumentation import using_session, using_user

from rag_assistant.agent.graph import AgentPipeline, AgentResult, new_thread_id
from rag_assistant.agent.rules import load_business_rules
from rag_assistant.agent.tools import ToolCall
from rag_assistant.cache.keys import CacheScope, collection_hashes, kb_version
from rag_assistant.cache.semantic import SemanticCache, sources_of
from rag_assistant.cache.store import CacheStore
from rag_assistant.config import Settings, StageConfig, get_settings, load_prompts, load_stage
from rag_assistant.embeddings import Embedder
from rag_assistant.graph.handoff import MemoryTicketStore, TicketStore
from rag_assistant.llm import add_usage, make_chat_model, usage_since, usage_snapshot
from rag_assistant.pipeline import Answer, Pipeline
from rag_assistant.routing.router import RouteDecision, Router, route_completer
from rag_assistant.schemas import Turn, User, load_catalogue
from rag_assistant.security.sanitize import compile_patterns
from rag_assistant.tracing.spans import set_attributes, span

KNOWLEDGE_TOOL = "search_knowledge_base"


def _ms_since(start: float) -> float:
    """Milliseconds since ``start``."""
    return round((time.perf_counter() - start) * 1000, 1)


def knowledge_trace(question: str, answer: Answer, ms: float) -> AgentResult:
    """The agent-shaped trace of a knowledge-route answer: one knowledge search."""
    handoff = answer.path.handoff_reason if answer.path is not None else None
    result = {"status": "not_found" if handoff else "answered", "route": "knowledge"}
    guard = list(answer.path.guard_problems) if answer.path is not None else []
    return AgentResult(
        text=answer.text,
        calls=[ToolCall(KNOWLEDGE_TOOL, {"question": question}, result, ms)],
        passages=list(answer.context),
        tool_calls=1,
        model_calls=0,
        generations=answer.path.generations if answer.path is not None else 0,
        hit_step_limit=False,
        guard_problems=guard,
        outcome="answered" if answer.model_text is not None else "fallback",
        ms=ms,
    )


class RoutedPipeline:
    """v12: the router, the knowledge pipeline, the agent and the semantic cache."""

    def __init__(
        self,
        stage: StageConfig,
        router: Router,
        knowledge: Pipeline,
        agent: AgentPipeline,
        reference_date: date,
        cache: SemanticCache | None = None,
    ) -> None:
        """Assemble from built parts (``from_stage`` builds the real ones)."""
        if not stage.routing:
            raise ValueError(f"stage {stage.name} has routing: false")
        self.stage = stage
        self.router = router
        self._knowledge = knowledge
        self._agent = agent
        self._reference_date = reference_date
        self.cache = cache
        self._kb_versions: dict[str, str] = {}

    @classmethod
    def from_stage(
        cls,
        stage: str | StageConfig,
        settings: Settings | None = None,
        tickets: TicketStore | None = None,
        allow_redteam: bool = False,
        persist: bool = False,
        use_cache: bool | None = None,
    ) -> RoutedPipeline:
        """Build v12 from config. ``use_cache`` False (``--no-cache``) turns the semantic
        cache off for this run; None follows ``cache.semantic``."""
        stage = load_stage(stage) if isinstance(stage, str) else stage
        settings = settings or get_settings()
        prompts = load_prompts()
        manifest = settings.paths.resolve(settings.paths.generated_dir) / "manifest.json"
        catalogue = load_catalogue(manifest)
        router = Router(
            catalogue,
            prompts["route_question"],
            route_completer(make_chat_model(settings, settings.llm.small_model)),
        )
        knowledge = Pipeline.from_stage(stage, settings, MemoryTicketStore(), allow_redteam)
        agent = AgentPipeline.from_stage(stage, settings, tickets, allow_redteam, persist)
        cache = None
        cache_on = settings.cache.semantic if use_cache is None else use_cache
        if stage.semantic_cache and cache_on:
            patterns = compile_patterns(settings.injection.patterns) if settings.injection else []
            cache = SemanticCache(
                CacheStore(settings.cache.resolved_semantic_path),
                Embedder(settings.embedding).embed_one,
                settings.cache.semantic_threshold,
                catalogue,
                patterns,
            )
        reference = load_business_rules().reference_date
        return cls(stage, router, knowledge, agent, reference, cache)

    # ------------------------------------------------------------------ answering

    def route(
        self, question: str, history: Sequence[Turn], user: User, thread_id: str
    ) -> RouteDecision:
        """The route; a thread with a draft awaiting approval stays with the agent."""
        if self.stage.approval and self._agent.pending(thread_id, user) is not None:
            return RouteDecision("agent", "a draft is waiting for approval", "rules")
        return self.router.route(question, history)

    def answer(
        self,
        question: str,
        user: User | None = None,
        history: Sequence[Turn] = (),
        retrieve_k: int | None = None,
        thread_id: str | None = None,
    ) -> Answer:
        """Route ``question`` and answer it for ``user`` (see the module docstring)."""
        if user is None:
            raise ValueError("v12 needs a signed-in user")
        thread_id = thread_id or new_thread_id()
        before = usage_snapshot()
        start = time.perf_counter()
        with (
            using_session(thread_id),
            using_user(user.user_id),
            span(
                "routed.answer", "CHAIN", **{"input.value": question, "stage": self.stage.name}
            ) as sp,
        ):
            decision = self.route(question, history, user, thread_id)
            route_ms = _ms_since(start)
            if decision.route == "knowledge":
                answer, cache = self._answer_knowledge(question, user, history, retrieve_k)
            else:
                first = decision.route == "agent_search_first"
                answer = self._agent.answer(
                    question, user, history, retrieve_k, thread_id, first_search=first
                )
                cache = None
            remote = answer.agent.remote_usage if isinstance(answer.agent, AgentResult) else {}
            usage = add_usage(usage_since(before), remote)
            timings = {**answer.timings_ms, "route": route_ms, "total": _ms_since(start)}
            set_attributes(
                sp,
                {
                    "output.value": answer.text,
                    "router.route": decision.route,
                    "router.reason": decision.reason,
                    "cache.status": cache,
                    "cost.usage": usage,
                },
            )
        return replace(
            answer,
            route=decision.route,
            route_reason=f"{decision.decided_by}: {decision.reason}",
            cache=cache,
            usage=usage,
            timings_ms=timings,
        )

    def _scope(self, user: User) -> CacheScope:
        """The cache scope for ``user`` (the knowledge-base version per role, read once,
        with that role's own key)."""
        if user.role not in self._kb_versions:
            hashes = collection_hashes(self._knowledge.collections_for(user))
            self._kb_versions[user.role] = kb_version(hashes)
        return CacheScope(
            self.stage.name,
            user.region,
            user.role,
            self._reference_date.isoformat(),
            self._kb_versions[user.role],
        )

    def _answer_knowledge(
        self, question: str, user: User, history: Sequence[Turn], retrieve_k: int | None
    ) -> tuple[Answer, str]:
        """The knowledge route, through the cache when it is on; the cache outcome."""
        start = time.perf_counter()
        if self.cache is None:
            answer = self._knowledge.answer(question, user, history, retrieve_k)
            return self._with_trace(question, answer, start), "off"
        rewrite, _ = self._knowledge.rewrite(question, history)
        standalone = rewrite.rewrite.standalone_question
        codes = list(rewrite.rewrite.product_codes)
        scope = self._scope(user)
        found = self.cache.lookup(scope, standalone, codes)
        if found.hit and found.answer is not None:
            stored = found.answer
            answer = Answer(
                text=stored["text"],
                context=[],
                retrieved=[],
                timings_ms={"cache_lookup": _ms_since(start)},
                rewrite=rewrite,
                region_filter=self._knowledge.regions_for(user),
                sources=sources_of(stored),
                model_text=stored.get("model_text"),
            )
            return self._with_trace(question, answer, start), f"hit ({found.similarity:.3f})"
        answer = self._knowledge.answer(question, user, history, retrieve_k)
        why = self.cache.unstorable(question, answer)
        if why is None:
            self.cache.save(scope, standalone, codes, answer)
            status = "miss, stored"
        else:
            status = f"miss, not stored: {why}"
        return self._with_trace(question, answer, start), status

    @staticmethod
    def _with_trace(question: str, answer: Answer, start: float) -> Answer:
        """The answer with its agent-shaped knowledge trace."""
        return replace(answer, agent=knowledge_trace(question, answer, _ms_since(start)))

    # ------------------------------------------------------------------ the agent's API

    def __getattr__(self, name: str) -> object:
        """Everything else (approve, reject, pending, submitter, audit...) is the agent's."""
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._agent, name)

    def close(self) -> None:
        """Close the knowledge pipeline, the agent (and its MCP servers) and the cache."""
        self._knowledge.close()
        self._agent.close()
        if self.cache is not None:
            self.cache.store.close()

    def __enter__(self) -> RoutedPipeline:
        """Enter the context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close everything."""
        self.close()
