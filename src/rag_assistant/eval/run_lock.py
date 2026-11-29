"""One run at a time per evaluation script.

Two copies of the same script running together each append the same scored rows,
which is how `results/v10/ragas.jsonl` got duplicate rows in Session 13. Each script
takes an OS file lock in `paths.lock_dir` before it starts. The operating system releases
the lock when the process exits, even after a crash, so a stale lock never blocks the
next run. Different scripts take different locks, so the judge and RAGAS, which use
separate Groq quotas, can still run side by side.
"""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import IO

from rag_assistant.config import get_settings

LOCKED_EXIT_CODE = 3


class RunLockedError(RuntimeError):
    """Another process holds the lock."""


def _acquire(handle: IO[str]) -> None:
    """Take an exclusive, non-blocking lock on ``handle`` (OSError if it is held)."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release(handle: IO[str]) -> None:
    """Release the lock taken by :func:`_acquire`."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def run_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on ``path`` for the duration of the block.

    Args:
        path: The lock file (created if missing; its content is never used).

    Raises:
        RunLockedError: Another process, or another handle in this one, holds the lock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        try:
            _acquire(handle)
        except OSError as err:
            raise RunLockedError(
                f"Another run holds {path.name}; wait for it to finish, then run again."
            ) from err
        try:
            yield
        finally:
            _release(handle)


def lock_path(name: str) -> Path:
    """The lock file for the script ``name`` (in ``paths.lock_dir``)."""
    settings = get_settings()
    return settings.paths.resolve(settings.paths.lock_dir) / f"{name}.lock"


def single_run(name: str) -> Callable[[Callable[[], int]], Callable[[], int]]:
    """Decorate a script's ``main`` so only one copy of it runs at a time.

    The decorated ``main`` exits with :data:`LOCKED_EXIT_CODE` without running when
    another copy holds the lock.

    Args:
        name: The lock's name, one per script (for example ``"ragas"``).
    """

    def wrap(main: Callable[[], int]) -> Callable[[], int]:
        @functools.wraps(main)
        def locked_main() -> int:
            with ExitStack() as stack:
                try:
                    stack.enter_context(run_lock(lock_path(name)))
                except RunLockedError as err:
                    print(err, file=sys.stderr)
                    return LOCKED_EXIT_CODE
                return main()

        return locked_main

    return wrap
