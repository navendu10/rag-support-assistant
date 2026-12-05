"""scripts/bootstrap.py and the .env placeholders (Session 16): safe to run twice, never
creates or overwrites .env, never prints a key."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from rag_assistant.security.access_setup import env_value, init_admin_key, is_placeholder

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")


def load_bootstrap() -> object:
    """Import scripts/bootstrap.py as a module."""
    spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "scripts" / "bootstrap.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["bootstrap"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_example_placeholders_count_as_unset() -> None:
    """Every key value .env.example ships with is a placeholder."""
    for name in (
        "GROQ_API_KEY",
        "WEAVIATE_ADMIN_KEY",
        "WEAVIATE_CUSTOMER_KEY",
        "WEAVIATE_AGENT_KEY",
    ):
        assert is_placeholder(env_value(EXAMPLE, name)), name
    assert not is_placeholder("a-real-looking-key-value")


def test_admin_key_replaces_the_example_placeholder_once(tmp_path: Path) -> None:
    """A copied example gets a random admin key; a second run keeps it; other lines stay."""
    env = tmp_path / ".env"
    env.write_text(EXAMPLE.replace("your-groq-api-key-here", "planted-groq-mine"), encoding="utf-8")
    key, created = init_admin_key(env)
    assert created and key != "your-weaviate-admin-key-here" and len(key) >= 32
    text = env.read_text(encoding="utf-8")
    assert env_value(text, "WEAVIATE_ADMIN_KEY") == key
    assert env_value(text, "GROQ_API_KEY") == "planted-groq-mine"
    again, created_again = init_admin_key(env)
    assert (again, created_again) == (key, False)
    assert env.read_text(encoding="utf-8") == text


def test_check_env_never_creates_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without .env it stops with instructions and writes nothing."""
    bootstrap = load_bootstrap()
    missing = tmp_path / ".env"
    monkeypatch.setattr(bootstrap, "DEFAULT_ENV_PATH", missing)
    with pytest.raises(SystemExit, match="Copy-Item .env.example .env"):
        bootstrap.check_env()
    assert not missing.exists()


def test_check_env_refuses_the_placeholder_groq_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The example's Groq placeholder is not a key; the file is left as it was."""
    bootstrap = load_bootstrap()
    env = tmp_path / ".env"
    env.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.setattr(bootstrap, "DEFAULT_ENV_PATH", env)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="GROQ_API_KEY"):
        bootstrap.check_env()
    assert env.read_text(encoding="utf-8") == EXAMPLE


def test_output_is_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Anything a step prints has every .env value replaced, masked fragments included."""
    bootstrap = load_bootstrap()
    env = tmp_path / ".env"
    env.write_text(
        "GROQ_API_KEY=planted-groq-test-1234\nWEAVIATE_AGENT_KEY=agentkey99999\n", "utf-8"
    )
    monkeypatch.setattr(bootstrap, "DEFAULT_ENV_PATH", env)
    shown = bootstrap.redact("key planted-groq-test-1234 and agentkey99999 here")
    assert "planted-groq-test-1234" not in shown and "agentkey99999" not in shown


def test_bootstrap_prints_no_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """A full run with every external step faked prints step lines only, no key, and
    shows the output of setup_access.py (which masks keys) nowhere."""
    bootstrap = load_bootstrap()
    shown: list[list[str]] = []
    monkeypatch.setattr(bootstrap, "check_env", lambda: bootstrap.say(1, ".env found"))
    monkeypatch.setattr(bootstrap, "init_admin_key", lambda path: ("adminkey-secret-xyz", False))
    monkeypatch.setattr(bootstrap, "wait_for_weaviate", lambda: None)
    monkeypatch.setattr(bootstrap, "collections_exist", lambda names: True)

    def run(args: list[str], show: bool = False) -> None:
        shown.append(args)
        if show:
            print("[PASS] Weaviate ok")

    monkeypatch.setattr(bootstrap, "run", run)
    assert bootstrap.main() == 0
    out = capsys.readouterr().out
    assert "adminkey" not in out  # not even a masked prefix
    assert any("setup_access.py" in " ".join(a) for a in shown)
    assert "[7/7]" in out and "run_app.py" in out
