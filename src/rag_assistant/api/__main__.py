"""Run the API: ``python -m rag_assistant.api`` (127.0.0.1:8000 by default).

The settings come from ``load_role_settings``: the process never holds
``WEAVIATE_ADMIN_KEY``. The pipeline is the stage in ``api.stage`` (v12), opened with
persistence, as ``chat.py`` does: paused drafts, tickets and the audit log are kept on
disk (all git-ignored).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator

import uvicorn
from fastapi import FastAPI

from rag_assistant.agent.graph import open_pipeline
from rag_assistant.api.app import Backend, create_app
from rag_assistant.api.health import HealthCheck, stage_checks
from rag_assistant.config import Settings, load_role_settings, load_stage
from rag_assistant.schemas import load_users
from rag_assistant.tracing.setup import init_tracing


def build_app(settings: Settings) -> FastAPI:
    """The production app: v12 opened on start-up, health checks with the agent key."""
    stage = load_stage(settings.api.stage)
    if not stage.routing or stage.redteam_only:
        raise SystemExit(f"api.stage must be a routing stage (v12), not {stage.name}")

    def backend() -> Iterator[Backend]:
        with open_pipeline(stage, settings, persist=True) as pipeline:
            yield pipeline  # type: ignore[misc]

    users = load_users(settings.paths.resolve(settings.paths.users_file))
    health = HealthCheck(stage_checks(stage, settings), settings.api.health_ttl_seconds)
    return create_app(backend(), users, settings.api, health, role_secrets(settings))


def role_secrets(settings: Settings) -> list[str]:
    """The keys this process holds (Groq, customer, agent), to redact from its error log."""
    keys = [settings.groq_api_key, settings.weaviate_customer_key, settings.weaviate_agent_key]
    return [k.get_secret_value() for k in keys if k is not None]


def main() -> int:
    """Start uvicorn on ``api.host``:``api.port`` (this machine only by default)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = load_role_settings()
    init_tracing(settings, "api")  # only if TRACING=1 (docs/tracing.md)
    app = build_app(settings)
    uvicorn.run(app, host=settings.api.host, port=settings.api.port, server_header=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
