"""Test-wide options: tests that call Groq run only when asked (Session 14).

A test marked ``llm`` makes model calls (the query rewriter, generation, the agent or
the judge). It is **skipped** unless pytest runs with ``--run-llm``, whatever ``-m``
selects, so ``pytest``, ``pytest -m integration`` and ``pytest -m security`` make no
model calls by themselves::

    pytest -m security               # Weaviate RBAC checks; the model-calling ones skipped
    pytest -m security --run-llm     # also the ones that rewrite questions (cached)

With ``--run-llm`` the calls go through the SQLite LLM cache (``cache.enabled``), so a
repeated run is free. If the cache is switched off, the ``llm`` tests are skipped rather
than calling Groq uncached.
"""

from __future__ import annotations

import pytest

RUN_LLM = "--run-llm"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--run-llm``."""
    parser.addoption(
        RUN_LLM,
        action="store_true",
        default=False,
        help="also run tests marked llm (they call Groq, through the LLM cache)",
    )


def llm_skip_reason(config: pytest.Config) -> str | None:
    """Why ``llm`` tests are skipped in this run (None: they run)."""
    if not config.getoption(RUN_LLM):
        return f"calls Groq: run with {RUN_LLM}"
    from rag_assistant.config import get_settings

    try:
        cache_on = get_settings().cache.enabled
    except Exception:  # noqa: BLE001 - no usable settings: the tests can't call Groq anyway
        return "settings unavailable (no .env?)"
    return None if cache_on else "the LLM cache is off (cache.enabled): no uncached calls"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip every ``llm`` test unless ``--run-llm`` was given and the cache is on."""
    marked = [item for item in items if item.get_closest_marker("llm")]
    if not marked:
        return
    reason = llm_skip_reason(config)
    if reason is None:
        return
    for item in marked:
        item.add_marker(pytest.mark.skip(reason=reason))
