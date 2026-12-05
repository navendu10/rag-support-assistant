"""Typed application settings loaded from YAML, .env and environment variables.

Precedence (highest first): explicit keyword arguments, environment variables,
the .env file, then the YAML config file. Nested values can be overridden from
the environment with ``__`` as a delimiter, e.g. ``LLM__SMALL_MODEL``.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIGS_DIR = PROJECT_ROOT / "configs"
DEFAULT_CONFIG_PATH = CONFIGS_DIR / "base.yaml"
STAGES_DIR = CONFIGS_DIR / "stages"
PROMPTS_PATH = CONFIGS_DIR / "prompts.yaml"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"
CONFIG_PATH_ENV_VAR = "RAG_CONFIG_FILE"


class WeaviateSettings(BaseModel):
    """Connection details for the Weaviate vector database."""

    url: HttpUrl = HttpUrl("http://localhost:8080")
    grpc_port: int = Field(default=50051, gt=0, lt=65536)

    @property
    def host(self) -> str:
        """Hostname part of the HTTP URL."""
        return self.url.host or "localhost"

    @property
    def http_port(self) -> int:
        """Port part of the HTTP URL (defaults to the scheme's port)."""
        return self.url.port or (443 if self.url.scheme == "https" else 80)

    @property
    def secure(self) -> bool:
        """Whether the connection uses TLS."""
        return self.url.scheme == "https"


class EmbeddingSettings(BaseModel):
    """Which FastEmbed model to use and the vector size it produces."""

    model_name: str = Field(min_length=1)
    dimension: int = Field(gt=0)


class LLMSettings(BaseModel):
    """Groq model names and generation defaults."""

    small_model: str = Field(min_length=1)
    large_model: str = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    timeout_seconds: float = Field(default=30, gt=0)
    reasoning_effort: Literal["low", "medium", "high"] | None = "low"
    max_completion_tokens: int = Field(default=2048, gt=0)
    # Session 13: RAGAS scoring alone runs on its own small model, with its own daily
    # quota; the judge and the query rewriter stay on small_model. Qwen3 models take
    # "none" (no thinking, clean JSON) or "default".
    ragas_model: str = Field(default="qwen/qwen3.8-27b", min_length=1)
    ragas_reasoning_effort: Literal["none", "default"] | None = "none"
    # qwen3.8-27b allows 1,000 output tokens per minute on the free tier: 500 per call (and
    # 2 requests a minute) stays under it.
    ragas_max_completion_tokens: int = Field(default=500, gt=0)
    # Faithfulness verdicts write a reason per statement (~90 tokens each): a long answer's
    # verdicts don't fit in one 500-token reply, so they are asked this many at a time.
    ragas_nli_batch_size: int = Field(default=6, gt=0)

    @property
    def generation_model(self) -> str:
        """Model that writes answers (the large model)."""
        return self.large_model

    @property
    def judge_model(self) -> str:
        """Model that grades answers (the small model)."""
        return self.small_model


class RateLimitSettings(BaseModel):
    """Client-side limits that keep us under Groq's free tier (per model)."""

    requests_per_minute: int = Field(default=25, gt=0)
    tokens_per_minute: int = Field(default=7000, gt=0)
    expected_output_tokens: int = Field(default=500, ge=0)
    max_retries: int = Field(default=6, ge=0)
    backoff_base_seconds: float = Field(default=2.0, gt=0)
    backoff_max_seconds: float = Field(default=60.0, gt=0)
    max_retry_after_seconds: float = Field(default=120.0, gt=0)


class CacheSettings(BaseModel):
    """LangChain SQLite response cache."""

    enabled: bool = True
    path: Path = Path(".cache/llm_cache.sqlite")
    # Session 15: the semantic cache of knowledge-route answers (cache/, v12 only).
    # ``semantic: false`` (or --no-cache) turns it off; the threshold is chosen on
    # data/golden/cache_cases.jsonl (docs/routing-and-cache.md).
    semantic: bool = True
    semantic_path: Path = Path(".cache/semantic_cache.sqlite")
    semantic_threshold: float = Field(default=0.97, gt=0.0, le=1.0)

    @property
    def resolved_semantic_path(self) -> Path:
        """Absolute semantic-cache path (relative paths are under the project root)."""
        p = self.semantic_path
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def resolved_path(self) -> Path:
        """Absolute cache path (relative paths are under the project root)."""
        return self.path if self.path.is_absolute() else PROJECT_ROOT / self.path


class PathSettings(BaseModel):
    """Where data, golden sets and results live (relative to the project root)."""

    generated_dir: Path = Path("data/generated")
    golden_file: Path = Path("data/golden/questions.jsonl")
    users_file: Path = Path("data/users.json")
    results_dir: Path = Path("results")
    # Session 13: one lock file per evaluation script (eval/run_lock.py); git-ignored
    lock_dir: Path = Path(".state/locks")

    def resolve(self, path: Path) -> Path:
        """Resolve a configured path against the project root."""
        return path if path.is_absolute() else PROJECT_ROOT / path


class EvalSettings(BaseModel):
    """Evaluation harness settings."""

    recall_k: int = Field(default=5, gt=0)
    # Session 13: the correctness judge's prompt (a key in configs/prompts.yaml)
    correctness_prompt: str = "judge_correctness_v2"


class QuerySettings(BaseModel):
    """Query rewriting (Session 6): how much chat history the rewriter sees, and retries."""

    history_turns: int = Field(default=6, ge=0, description="latest turns given to the rewriter")
    max_attempts: int = Field(default=2, ge=1, description="1 call plus retries on invalid output")


class GroundingSettings(BaseModel):
    """Grounded generation (Session 8): retries on invalid structured output."""

    max_attempts: int = Field(default=2, ge=1, description="1 call plus retries on invalid output")


class InjectionSettings(BaseModel):
    """Prompt-injection defences (Session 9): the phrases and terms the layers look for.

    ``patterns`` (regular expressions, case-insensitive) flag instruction-like text at
    ingestion. ``claim_phrases`` are promises the output guard allows only when a cited
    store source contains them. ``attribution_terms`` mark a sentence as attributing a fact
    to the seller. ``voltcart_policy_terms`` mark a sentence as stating VoltCart's own
    policy, which always needs a store source.
    """

    patterns: list[str] = Field(min_length=1)
    claim_phrases: list[str] = Field(min_length=1)
    attribution_terms: list[str] = Field(min_length=1)
    voltcart_policy_terms: list[str] = Field(min_length=1)
    promise_terms: list[str] = Field(default_factory=list)  # Session 13: promises without a figure
    max_generations: int = Field(default=3, ge=1, description="answer generations per question")


class HandoffSettings(BaseModel):
    """Human handoff (Session 8): where customer tickets are appended (git-ignored)."""

    tickets_path: Path = Path("data/tickets/tickets.jsonl")


class ApprovalSettings(BaseModel):
    """Human approval for write actions (Session 11, v9): where state, tickets and the
    audit log live (all git-ignored), and the per-user daily ticket limit."""

    checkpoint_path: Path = Path(".state/checkpoints.db")
    tickets_db: Path = Path("data/tickets/tickets.db")
    audit_path: Path = Path("data/audit/audit.jsonl")
    max_tickets_per_day: int = Field(default=3, ge=1, description="per user, per UTC day")


class TracingSettings(BaseModel):
    """Tracing to a local Arize Phoenix (Session 14; ``tracing/``, docs/tracing.md).

    The ``phoenix:`` block of configs/base.yaml. Off unless ``enabled`` there or
    ``TRACING=1`` in the environment. The endpoint must be
    on this machine (or the compose service ``phoenix``): traces are never sent anywhere
    else, and a remote endpoint is refused at start-up.
    """

    enabled: bool = False
    endpoint: str = "http://localhost:6006/v1/traces"
    project: str = Field(default="voltcart", min_length=1)
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "::1", "phoenix")


class RateWindow(BaseModel):
    """At most ``requests`` in any ``seconds``-long window."""

    requests: int = Field(default=10, ge=1)
    seconds: float = Field(default=60.0, gt=0)


class ApiSettings(BaseModel):
    """The FastAPI service (Session 16; ``api/``, docs/architecture.md).

    It listens on this machine only. ``ui_origins`` are the only origins CORS allows;
    sessions are held in server memory and end after ``session_idle_minutes``.
    """

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    stage: str = "v12"
    ui_origins: tuple[str, ...] = ("http://127.0.0.1:8501", "http://localhost:8501")
    chat_rate: RateWindow = Field(default_factory=RateWindow)
    session_idle_minutes: float = Field(default=30.0, gt=0)
    max_sessions: int = Field(default=50, ge=1)
    max_message_chars: int = Field(default=2000, ge=1)
    health_ttl_seconds: float = Field(default=300.0, ge=0)


class UiSettings(BaseModel):
    """The Streamlit UI (Session 16; ``ui/``). It talks only to ``api_url``."""

    host: str = "127.0.0.1"
    port: int = Field(default=8501, ge=1, le=65535)
    api_url: str = "http://127.0.0.1:8000"
    phoenix_url: str = "http://localhost:6006"
    timeout_seconds: float = Field(default=180.0, gt=0)


class Settings(BaseSettings):
    """Top-level settings object for the whole application."""

    model_config = SettingsConfigDict(
        yaml_file=DEFAULT_CONFIG_PATH,
        env_file=DEFAULT_ENV_PATH,
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    groq_api_key: SecretStr
    # Weaviate API keys (Session 7), read from .env; see docs/security.md. Optional so
    # unit tests and CI need none. The admin key is for ingestion, setup_access.py and the
    # deliberately insecure v0-v4 stages; customer and agent keys follow the user's role.
    weaviate_admin_key: SecretStr | None = None
    weaviate_customer_key: SecretStr | None = None
    weaviate_agent_key: SecretStr | None = None
    weaviate: WeaviateSettings
    embedding: EmbeddingSettings
    llm: LLMSettings
    rate_limit: RateLimitSettings = Field(default_factory=RateLimitSettings)
    cache: CacheSettings = Field(default_factory=CacheSettings)
    paths: PathSettings = Field(default_factory=PathSettings)
    eval: EvalSettings = Field(default_factory=EvalSettings)
    query: QuerySettings = Field(default_factory=QuerySettings)
    grounding: GroundingSettings = Field(default_factory=GroundingSettings)
    handoff: HandoffSettings = Field(default_factory=HandoffSettings)
    approval: ApprovalSettings = Field(default_factory=ApprovalSettings)
    injection: InjectionSettings | None = None
    # Not named ``tracing``: pydantic-settings would read the TRACING=1 switch as this block.
    phoenix: TracingSettings = Field(default_factory=TracingSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    ui: UiSettings = Field(default_factory=UiSettings)

    @field_validator("groq_api_key")
    @classmethod
    def _key_not_blank(cls, value: SecretStr) -> SecretStr:
        """Reject an empty or whitespace-only API key."""
        if not value.get_secret_value().strip():
            raise ValueError("GROQ_API_KEY is empty")
        return value

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Add the YAML file as the lowest-priority source."""
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )


def load_settings(
    config_path: str | Path | None = None,
    env_file: str | Path | None = DEFAULT_ENV_PATH,
) -> Settings:
    """Build settings from a specific YAML file and optional .env file.

    Args:
        config_path: YAML file to read. Defaults to ``$RAG_CONFIG_FILE`` or
            ``configs/base.yaml``.
        env_file: .env file to read, or ``None`` to read only real environment
            variables (useful in tests).

    Returns:
        A validated ``Settings`` instance.
    """
    path = Path(config_path or os.environ.get(CONFIG_PATH_ENV_VAR) or DEFAULT_CONFIG_PATH)
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")

    class _Settings(Settings):
        model_config = SettingsConfigDict(yaml_file=path, env_file=env_file)

    return _Settings()


def load_role_settings(
    config_path: str | Path | None = None,
    env_file: str | Path | None = DEFAULT_ENV_PATH,
) -> Settings:
    """Settings that never hold ``WEAVIATE_ADMIN_KEY`` (Session 16).

    For the API, the UI and the MCP server: they act only as a signed-in role (customer
    or agent key). The admin key's value is discarded while the settings are validated,
    so the object never holds it and ``admin_key()`` raises if anything asks.
    """
    path = Path(config_path or os.environ.get(CONFIG_PATH_ENV_VAR) or DEFAULT_CONFIG_PATH)
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")

    class _RoleSettings(Settings):
        model_config = SettingsConfigDict(yaml_file=path, env_file=env_file)

        @field_validator("weaviate_admin_key", mode="before")
        @classmethod
        def _drop_admin_key(cls, value: object) -> None:
            """Discard the admin key, whatever was configured."""
            return None

    return _RoleSettings()


def with_semantic_cache(settings: Settings, on: bool) -> Settings:
    """``settings`` with the semantic cache (Session 15) switched on or off for this run."""
    return settings.model_copy(update={"cache": settings.cache.model_copy(update={"semantic": on})})


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, loading them on first use."""
    return load_settings()


# ------------------------------------------------------------------ Stages


# TEXT properties that keyword (BM25) search may use; they match ingestion/store.py.
KEYWORD_PROPERTIES = ("text", "title", "product_code", "section")
_QUERY_PROPERTY = re.compile(r"^(?P<name>[a-z_]+)(?:\^(?P<boost>\d+(?:\.\d+)?))?$")


class HybridConfig(BaseModel):
    """Settings for ``search: hybrid`` (BM25 keyword search fused with vector search).

    ``alpha`` weights the two: 1.0 is pure vector, 0.0 is pure keyword. With
    ``alpha_strategy: dynamic`` the retriever uses ``code_alpha`` when the question
    contains a product or error code and ``default_alpha`` otherwise.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    alpha_strategy: Literal["fixed", "dynamic"] = "fixed"
    alpha: float | None = Field(default=None, ge=0.0, le=1.0, description="fixed only")
    code_alpha: float | None = Field(default=None, ge=0.0, le=1.0, description="dynamic only")
    default_alpha: float | None = Field(default=None, ge=0.0, le=1.0, description="dynamic only")
    fusion: Literal["relative_score", "ranked"] = "relative_score"
    query_properties: tuple[str, ...] = ("text", "title", "product_code^2")

    @field_validator("query_properties")
    @classmethod
    def _known_properties(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Each entry is a keyword-searchable property, optionally boosted (``name^2``)."""
        if not value:
            raise ValueError("query_properties must not be empty")
        names = []
        for entry in value:
            match = _QUERY_PROPERTY.match(entry)
            if match is None or match["name"] not in KEYWORD_PROPERTIES:
                raise ValueError(
                    f"query property {entry!r} must be one of {KEYWORD_PROPERTIES}, "
                    "optionally with a boost such as '^2'"
                )
            names.append(match["name"])
        if len(set(names)) != len(names):
            raise ValueError("query_properties lists a property twice")
        return value

    @model_validator(mode="after")
    def _alphas_match_strategy(self) -> HybridConfig:
        """fixed needs ``alpha`` only; dynamic needs ``code_alpha`` and ``default_alpha`` only."""
        dynamic = (self.code_alpha, self.default_alpha)
        if self.alpha_strategy == "fixed":
            if self.alpha is None or dynamic != (None, None):
                raise ValueError("alpha_strategy fixed needs alpha and no code/default_alpha")
        elif self.alpha is not None or None in dynamic:
            raise ValueError("alpha_strategy dynamic needs code_alpha and default_alpha, no alpha")
        return self


# How reranked candidates are ordered: by the cross-encoder alone, by reciprocal rank
# fusion with the search rank, or by a weighted blend of the two normalised scores.
RerankFusion = Literal["replace", "rrf", "blend"]

# Fields that decide what ingestion stores; a stage reusing an index must match them.
INGESTION_FIELDS = ("chunking", "chunk_size", "chunk_overlap", "min_chunk_chars")


class InjectionConfig(BaseModel):
    """The switchable injection-defence layers of a stage (Session 9, v7).

    Layer 1 (``sanitize_ingestion``) works at ingestion, so it decides what a stage's
    collections hold; layers 2 and 3 work at question time. Layer 4 (no secrets in the
    data) is a test, not a switch.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    sanitize_ingestion: bool
    tagged_sources: bool
    output_guard: bool


# Reranked stages are scored on recall@5, so at least 5 candidates are needed.
MIN_FETCH_K = 5
# access_control stages store each audience in its own collection (Session 7).
AUDIENCES = ("public", "internal")


class StageConfig(BaseModel):
    """On/off switches for one pipeline stage (``configs/stages/<name>.yaml``).

    v0 is the naive baseline. Each later session implements one or more switches;
    until then, ``ensure_supported`` rejects any non-v0 value.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[A-Za-z0-9_]+$")
    description: str = ""
    chunking: Literal["fixed", "structure"]
    chunk_size: int = Field(gt=0)
    chunk_overlap: int = Field(ge=0)
    min_chunk_chars: int = Field(default=200, ge=0, description="structure chunking only")
    search: Literal["vector", "hybrid"]
    hybrid: HybridConfig | None = None
    rerank: bool
    rerank_model: str | None = Field(default=None, min_length=1, description="rerank only")
    fetch_k: int | None = Field(default=None, gt=0, le=100, description="rerank only")
    min_score: float | None = Field(
        default=None, ge=0.0, le=1.0, description="corrective_flow only: retry trigger"
    )
    rerank_fusion: RerankFusion | None = Field(default=None, description="rerank only")
    rerank_blend_weight: float | None = Field(
        default=None, ge=0.0, le=1.0, description="blend only: weight of the rerank score"
    )
    index: str | None = Field(
        default=None,
        pattern=r"^Chunks_[A-Za-z0-9_]+$",
        description="reuse another stage's collection instead of ingesting a copy",
    )
    query_rewrite: bool
    use_history: bool
    region_filter: bool
    access_control: bool
    grounding: bool
    corrective_flow: bool
    retry_fetch_k: int | None = Field(
        default=None, gt=0, le=100, description="corrective_flow only: the wider search"
    )
    retry_top_k: int | None = Field(
        default=None, gt=0, le=50, description="corrective_flow only: the wider context"
    )
    injection_guard: bool
    injection: InjectionConfig | None = None
    redteam_only: bool = Field(
        default=False, description="only scripts/redteam.py may open it (unsanitised index)"
    )
    # Session 10: whether a corrective-flow handoff writes a customer ticket. True keeps
    # v6 and v7 exactly as evaluated; v8 sets it False (the agent decides, and only its
    # draft_ticket tool drafts anything).
    handoff_writes_ticket: bool = True
    agent: bool = False
    max_tool_calls: int | None = Field(
        default=None, gt=0, le=20, description="agent only: tool calls per question"
    )
    # Session 11: tickets can be submitted, but only after a person approves the exact
    # draft through the client (never through conversation text).
    approval: bool = False
    # Session 12: the agent loads its tools from the MCP server (mcp_server/), started for
    # the signed-in user, instead of calling agent/tools.py in-process.
    tools_via_mcp: bool = False
    # Session 14: only documents in force on the reference date (or an order's date) are
    # searched, identical chunks are stored once with every source, and content hashes
    # allow incremental re-ingestion. Written at ingestion, so the stage needs its own
    # collections (retrieval/freshness.py, ingestion/freshness.py, ADR 0011).
    freshness: bool = False
    # Session 15: a router sends each message to the knowledge pipeline, the agent, or the
    # agent with a first search; knowledge answers may come from the semantic cache
    # (routing/, cache/, ADR 0012).
    routing: bool = False
    semantic_cache: bool = False
    top_k: int = Field(gt=0, le=50)

    @model_validator(mode="after")
    def _overlap_smaller_than_chunk(self) -> StageConfig:
        """Chunk overlap must be smaller than the chunk size."""
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        if self.min_chunk_chars >= self.chunk_size:
            raise ValueError("min_chunk_chars must be smaller than chunk_size")
        return self

    @model_validator(mode="after")
    def _hybrid_settings_match_search(self) -> StageConfig:
        """``search: hybrid`` needs a ``hybrid`` block; ``search: vector`` must not have one."""
        if (self.search == "hybrid") != (self.hybrid is not None):
            raise ValueError("set a hybrid: block exactly when search is hybrid")
        return self

    @model_validator(mode="after")
    def _rerank_settings_match_switch(self) -> StageConfig:
        """``rerank: true`` needs a model and ``fetch_k``; ``rerank: false`` allows neither."""
        settings = (
            self.rerank_model,
            self.fetch_k,
            self.min_score,
            self.rerank_fusion,
            self.rerank_blend_weight,
        )
        if not self.rerank:
            if any(value is not None for value in settings):
                raise ValueError(
                    "rerank_model, fetch_k, min_score, rerank_fusion and rerank_blend_weight "
                    "need rerank: true"
                )
            return self
        if self.rerank_model is None or self.fetch_k is None or self.rerank_fusion is None:
            raise ValueError("rerank: true needs rerank_model, fetch_k and rerank_fusion")
        if (self.rerank_fusion == "blend") != (self.rerank_blend_weight is not None):
            raise ValueError("set rerank_blend_weight exactly when rerank_fusion is blend")
        if self.fetch_k < max(self.top_k, MIN_FETCH_K):
            raise ValueError(f"fetch_k must be at least max(top_k, {MIN_FETCH_K})")
        return self

    @model_validator(mode="after")
    def _history_needs_rewrite(self) -> StageConfig:
        """History reaches retrieval only through the rewriter, so it needs ``query_rewrite``."""
        if self.use_history and not self.query_rewrite:
            raise ValueError("use_history: true needs query_rewrite: true")
        return self

    @model_validator(mode="after")
    def _corrective_flow_settings(self) -> StageConfig:
        """``corrective_flow`` needs grounding, reranking, ``min_score`` and a wider retry
        (``retry_fetch_k`` > ``fetch_k``, ``retry_top_k`` > ``top_k``); those three settings
        need ``corrective_flow``."""
        retry = (self.min_score, self.retry_fetch_k, self.retry_top_k)
        if not self.corrective_flow:
            if any(value is not None for value in retry):
                raise ValueError(
                    "min_score, retry_fetch_k and retry_top_k need corrective_flow: true"
                )
            return self
        if not (self.grounding and self.rerank):
            raise ValueError("corrective_flow: true needs grounding: true and rerank: true")
        if self.min_score is None or self.retry_fetch_k is None or self.retry_top_k is None:
            raise ValueError("corrective_flow: true needs min_score, retry_fetch_k and retry_top_k")
        if self.retry_fetch_k <= int(self.fetch_k or 0):
            raise ValueError("retry_fetch_k must be larger than fetch_k (a wider search)")
        if not self.top_k < self.retry_top_k <= self.retry_fetch_k:
            raise ValueError("retry_top_k must be larger than top_k and at most retry_fetch_k")
        return self

    @model_validator(mode="after")
    def _injection_settings(self) -> StageConfig:
        """``injection_guard`` needs an ``injection`` block and the corrective flow (the
        output guard routes through it); the block needs ``injection_guard``."""
        if self.injection_guard != (self.injection is not None):
            raise ValueError("set an injection: block exactly when injection_guard is true")
        if self.injection_guard and not self.corrective_flow:
            raise ValueError("injection_guard: true needs corrective_flow: true")
        return self

    @model_validator(mode="after")
    def _agent_settings(self) -> StageConfig:
        """``agent`` builds on v7: it needs the injection layers (and so the corrective
        flow) and a tool-call limit; the limit needs ``agent``."""
        if self.agent != (self.max_tool_calls is not None):
            raise ValueError("set max_tool_calls exactly when agent is true")
        if self.agent and not self.injection_guard:
            raise ValueError("agent: true needs injection_guard: true (v7's protections)")
        if self.approval and not (self.agent and not self.handoff_writes_ticket):
            raise ValueError(
                "approval: true needs agent: true and handoff_writes_ticket: false "
                "(every ticket goes through the approval step)"
            )
        if self.tools_via_mcp and not self.approval:
            raise ValueError("tools_via_mcp: true builds on v9 (needs approval: true)")
        return self

    @model_validator(mode="after")
    def _freshness_settings(self) -> StageConfig:
        """``freshness`` writes validity dates and merged sources at ingestion, so it needs
        per-audience collections built by a freshness stage: its own, or (Session 15) a
        freshness stage's through ``index:`` (``check_index_owner`` checks the owner)."""
        if self.freshness and not self.access_control:
            raise ValueError("freshness: true needs access_control: true")
        return self

    @model_validator(mode="after")
    def _routing_settings(self) -> StageConfig:
        """Routing chooses between the pipeline and the agent, so it needs the agent; the
        semantic cache stores knowledge-route answers, so it needs routing."""
        if self.routing and not self.agent:
            raise ValueError("routing: true needs agent: true")
        if self.semantic_cache and not self.routing:
            raise ValueError("semantic_cache: true needs routing: true (knowledge route only)")
        return self

    @property
    def sanitizes(self) -> bool:
        """Whether ingestion runs layer 1 (sanitise third-party documents, drop flagged)."""
        return self.injection is not None and self.injection.sanitize_ingestion

    @property
    def collection_name(self) -> str:
        """Weaviate collection for this stage: ``index`` if set, else e.g. ``Chunks_v0``.

        Stages with ``access_control`` have two collections instead, named after this
        one; see ``audience_collections``.
        """
        return self.index or f"Chunks_{self.name}"

    @property
    def audience_collections(self) -> dict[str, str]:
        """``access_control`` only: audience -> collection, e.g. public -> Chunks_v5_public.

        A stage reusing an index (v6a and v6 set ``index: Chunks_v5``) reads its owner's
        collections.
        """
        if not self.access_control:
            raise ValueError(f"stage {self.name} has access_control: false")
        return {audience: f"{self.collection_name}_{audience}" for audience in AUDIENCES}

    @property
    def index_owner(self) -> str:
        """The stage whose ingestion builds this stage's collection (itself, unless reused)."""
        return self.collection_name.removeprefix("Chunks_")

    @property
    def reuses_index(self) -> bool:
        """True when this stage searches another stage's collection."""
        return self.index_owner != self.name

    def ensure_supported(self) -> None:
        """Raise ``NotImplementedError`` for any switch a later session will add."""
        problems = [
            f"{switch}={getattr(self, switch)!r} arrives in Session {session} ({feature})"
            for switch, (supported, session, feature) in UNIMPLEMENTED_SWITCHES.items()
            if getattr(self, switch) != supported
        ]
        if problems:
            raise NotImplementedError(
                f"Stage '{self.name}' uses features that are not implemented yet: "
                + "; ".join(problems)
            )


# switch -> (only supported value so far, session that adds the rest, feature)
# (chunking since Session 3, search since Session 4, rerank since Session 5,
# query_rewrite, use_history and region_filter since Session 6, access_control since
# Session 7, grounding, corrective_flow and min_score since Session 8, and
# injection_guard since Session 9: every switch is implemented.)
UNIMPLEMENTED_SWITCHES: dict[str, tuple[object, int, str]] = {}


def load_stage(name: str, stages_dir: Path = STAGES_DIR) -> StageConfig:
    """Load, validate and check support for ``configs/stages/<name>.yaml``."""
    path = stages_dir / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Stage config not found: {path}")
    stage = StageConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if stage.name != name:
        raise ValueError(f"{path.name} declares name '{stage.name}', expected '{name}'")
    stage.ensure_supported()
    if stage.reuses_index:
        check_index_owner(stage, stages_dir)
    return stage


def check_index_owner(stage: StageConfig, stages_dir: Path = STAGES_DIR) -> None:
    """A reused index must come from an existing stage with identical ingestion settings."""
    owner_path = stages_dir / f"{stage.index_owner}.yaml"
    if not owner_path.is_file():
        raise ValueError(f"{stage.name}: index {stage.index} has no stage {owner_path.name}")
    owner = StageConfig.model_validate(yaml.safe_load(owner_path.read_text(encoding="utf-8")))
    if owner.reuses_index:
        raise ValueError(f"{stage.name}: {owner.name} itself reuses an index; point at the owner")
    if owner.access_control != stage.access_control:
        raise ValueError(
            f"{stage.name} reuses {stage.index}, but only one of them has access_control"
        )
    if owner.freshness != stage.freshness:
        raise ValueError(
            f"{stage.name} reuses {stage.index}, but only one of them has freshness "
            "(validity dates and merged sources are written at ingestion)"
        )
    differ = [f for f in INGESTION_FIELDS if getattr(owner, f) != getattr(stage, f)]
    if owner.sanitizes != stage.sanitizes:
        differ.append("injection.sanitize_ingestion")
    if differ:
        raise ValueError(
            f"{stage.name} reuses {stage.index} but its {', '.join(differ)} differ from "
            f"{owner.name}; give it its own index"
        )


def load_prompts(path: Path = PROMPTS_PATH) -> dict[str, str]:
    """Load the prompt templates from ``configs/prompts.yaml``."""
    prompts = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(prompts, dict) or not all(isinstance(v, str) for v in prompts.values()):
        raise ValueError(f"{path} must map prompt names to strings")
    return prompts


def access_control_stages(stages_dir: Path = STAGES_DIR) -> list[StageConfig]:
    """Every stage that owns per-audience collections (v5, v7, v7raw), in name order.

    ``setup_access.py`` grants the roles read access to all of their collections.
    """
    stages = [
        StageConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted(stages_dir.glob("*.yaml"))
    ]
    return [s for s in stages if s.access_control and not s.reuses_index]


def load_injection_settings(config_path: Path = DEFAULT_CONFIG_PATH) -> InjectionSettings:
    """The ``injection:`` block of the YAML config, without the rest of ``Settings``.

    Unit tests and CI use it: it needs no API keys or ``.env``.
    """
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "injection" not in data:
        raise ValueError(f"{config_path} has no injection: block")
    return InjectionSettings.model_validate(data["injection"])
