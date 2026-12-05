"""The API's health check (Session 16): ``GET /health``.

Checks, each "ok" or a short problem description:

- ``weaviate``: the database answers, with the **agent role's key** (never the admin key);
- ``index``: the stage's collections pass the vector-index self-check (every chunk is
  found by its own vector, ``eval/retrieval_check.index_misses_with``). The agent role may
  read both the public and the internal collection, so one key covers both;
- ``orders_db`` and ``manifest``: the generated order database and document manifest;
- ``groq_key``: whether a Groq key is configured (never its value).

The result is cached for ``api.health_ttl_seconds``: the index check reads every chunk.
Messages never include a key: exceptions are reduced to their type name.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from rag_assistant.config import Settings, StageConfig

Check = Callable[[], str]
Clock = Callable[[], float]


@dataclass(frozen=True)
class HealthReport:
    """Each check's result and when the report was made."""

    checks: dict[str, str]
    made_at: float

    @property
    def ok(self) -> bool:
        """True when every check passed."""
        return all(v == "ok" for v in self.checks.values())


def run_check(check: Check) -> str:
    """Run one check; an exception becomes its type name only (no message, no key)."""
    try:
        return check()
    except Exception as exc:  # noqa: BLE001 - health reports failures, it never raises
        return f"failed ({type(exc).__name__})"


class HealthCheck:
    """Named checks, run together and cached for ``ttl`` seconds."""

    def __init__(self, checks: dict[str, Check], ttl: float, clock: Clock = time.monotonic):
        """``checks`` maps a name to a function returning "ok" or a problem."""
        self._checks = checks
        self._ttl = ttl
        self._clock = clock
        self._report: HealthReport | None = None
        self._lock = threading.Lock()

    def report(self) -> HealthReport:
        """The cached report, refreshed when older than the TTL."""
        with self._lock:
            now = self._clock()
            if self._report is None or now - self._report.made_at > self._ttl:
                results = {name: run_check(check) for name, check in self._checks.items()}
                self._report = HealthReport(results, now)
            return self._report

    def age(self, report: HealthReport) -> float:
        """Seconds since ``report`` was made."""
        return round(self._clock() - report.made_at, 1)


def stage_checks(stage: StageConfig, settings: Settings) -> dict[str, Check]:
    """The real checks for ``stage``: Weaviate and the index with the agent role's key."""
    from rag_assistant.eval.retrieval_check import index_misses_with
    from rag_assistant.ingestion.store import connect
    from rag_assistant.retrieval.access import key_for_role

    collections = sorted(stage.audience_collections.values())

    def weaviate() -> str:
        with connect(settings.weaviate, key_for_role("agent", settings)) as client:
            return "ok" if client.is_ready() else "not ready"

    def index() -> str:
        with connect(settings.weaviate, key_for_role("agent", settings)) as client:
            missing = [n for n in collections if not client.collections.exists(n)]
            if missing:
                return f"missing collections: {', '.join(missing)}"
            problems = index_misses_with(client, collections)
        return "ok" if not problems else "; ".join(problems)

    def exists(path_name: str) -> Check:
        def check() -> str:
            generated = settings.paths.resolve(settings.paths.generated_dir)
            return "ok" if (generated / path_name).is_file() else f"missing ({path_name})"

        return check

    def groq_key() -> str:
        return "ok" if settings.groq_api_key.get_secret_value().strip() else "not configured"

    return {
        "weaviate": weaviate,
        "index": index,
        "orders_db": exists("orders.db"),
        "manifest": exists("manifest.json"),
        "groq_key": groq_key,
    }
