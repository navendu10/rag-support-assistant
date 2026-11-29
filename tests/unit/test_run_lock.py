"""The evaluation run lock: one run per script at a time (eval/run_lock.py)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_assistant.eval import run_lock as lock_module
from rag_assistant.eval.run_lock import (
    LOCKED_EXIT_CODE,
    RunLockedError,
    run_lock,
    single_run,
)


@pytest.fixture
def lock_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ``paths.lock_dir`` at a temporary directory."""
    paths = SimpleNamespace(lock_dir=tmp_path / "locks", resolve=lambda p: p)
    monkeypatch.setattr(lock_module, "get_settings", lambda: SimpleNamespace(paths=paths))
    return tmp_path / "locks"


def test_a_held_lock_refuses_a_second_run(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "ragas.lock"
    with run_lock(path), pytest.raises(RunLockedError, match="ragas.lock"), run_lock(path):
        pass


def test_the_lock_is_free_again_after_the_run(tmp_path: Path) -> None:
    path = tmp_path / "ragas.lock"
    with run_lock(path):
        pass
    with run_lock(path):
        pass


def test_the_lock_is_released_when_the_run_fails(tmp_path: Path) -> None:
    path = tmp_path / "ragas.lock"
    with pytest.raises(ValueError), run_lock(path):
        raise ValueError("run failed")
    with run_lock(path):
        pass


def test_different_scripts_take_different_locks(lock_dir: Path) -> None:
    with run_lock(lock_dir / "evaluate.lock"), run_lock(lock_dir / "ragas.lock"):
        pass


def test_single_run_runs_main_when_the_lock_is_free(lock_dir: Path) -> None:
    calls: list[str] = []

    @single_run("ragas")
    def main() -> int:
        calls.append("ran")
        return 0

    assert main() == 0
    assert calls == ["ran"]


def test_single_run_skips_main_while_another_copy_runs(
    lock_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []

    @single_run("ragas")
    def main() -> int:
        calls.append("ran")
        return 0

    with run_lock(lock_dir / "ragas.lock"):
        assert main() == LOCKED_EXIT_CODE
    assert calls == []
    assert "wait for it to finish" in capsys.readouterr().err
