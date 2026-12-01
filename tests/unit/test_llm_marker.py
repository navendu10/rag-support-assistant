"""Tests that call Groq run only with ``--run-llm`` (tests/conftest.py, Session 14).

A plain ``pytest`` (or ``-m integration`` / ``-m security``) must make no model calls.
These checks keep it that way: the skip logic itself, and a scan that every integration
or security test module whose code calls the model carries the ``llm`` marker.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_assistant.config import Settings
from tests.conftest import RUN_LLM, llm_skip_reason

TESTS = Path(__file__).resolve().parents[1]
# Calls that reach a chat model: answering, rewriting, a chat turn, a model factory.
MODEL_CALL = re.compile(r"\.answer\(|\.rewrite\(|\.send\(|ChatGroq|make_chat_model")


def _config(run_llm: bool) -> SimpleNamespace:
    """A stand-in for pytest's config with only the option we read."""
    return SimpleNamespace(getoption=lambda name: run_llm if name == RUN_LLM else None)


def test_llm_tests_are_skipped_without_the_flag() -> None:
    """No --run-llm: skipped, and the reason says how to run them."""
    reason = llm_skip_reason(_config(False))  # type: ignore[arg-type]
    assert reason is not None and RUN_LLM in reason


def test_llm_tests_run_with_the_flag_and_the_cache_on(
    monkeypatch: pytest.MonkeyPatch, offline_settings: Settings
) -> None:
    """--run-llm with cache.enabled (the default): they run, through the cache."""
    import rag_assistant.config as config

    assert offline_settings.cache.enabled
    monkeypatch.setattr(config, "get_settings", lambda: offline_settings)
    assert llm_skip_reason(_config(True)) is None  # type: ignore[arg-type]


def test_llm_tests_never_run_uncached(
    monkeypatch: pytest.MonkeyPatch, offline_settings: Settings
) -> None:
    """With the cache switched off they are skipped, even with --run-llm."""
    import rag_assistant.config as config

    settings = offline_settings
    off = settings.model_copy(
        update={"cache": settings.cache.model_copy(update={"enabled": False})}
    )
    monkeypatch.setattr(config, "get_settings", lambda: off)
    reason = llm_skip_reason(_config(True))  # type: ignore[arg-type]
    assert reason is not None and "cache" in reason


@pytest.mark.parametrize(
    "path",
    sorted([*TESTS.glob("integration/test_*.py"), *TESTS.glob("security/test_*.py")]),
    ids=lambda p: p.name,
)
def test_every_module_that_calls_the_model_is_marked_llm(path: Path) -> None:
    """A test module that calls a chat model marks its tests llm (module or test level)."""
    source = path.read_text(encoding="utf-8")
    if MODEL_CALL.search(source):
        assert "pytest.mark.llm" in source, f"{path.name} calls the model but isn't marked llm"
