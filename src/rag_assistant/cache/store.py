"""The semantic cache's local store (Session 15): SQLite, git-ignored, one row per answer.

Rows are looked up by exact scope, product codes and literal tokens first; only the rows
that pass are compared by embedding. The store holds the rewritten question, its
embedding, and the answer's text and cited sources: nothing about the user beyond region
and role, which are part of the scope.
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    codes TEXT NOT NULL,
    literals TEXT NOT NULL,
    question TEXT NOT NULL,
    embedding TEXT NOT NULL,
    answer TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS answers_exact ON answers (scope, codes, literals);
"""


@dataclass(frozen=True)
class Match:
    """The best stored answer for a lookup and how similar its question was."""

    question: str
    similarity: float
    answer: dict


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two vectors (0 if either is all zeros)."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class CacheStore:
    """SQLite rows of cached answers."""

    def __init__(self, path: Path) -> None:
        """Open (and create) the store at ``path``."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)

    def best(
        self, scope: str, codes: Sequence[str], literals: Sequence[str], vector: Sequence[float]
    ) -> Match | None:
        """The most similar stored question with exactly this scope, codes and literals."""
        rows = self._db.execute(
            "SELECT question, embedding, answer FROM answers "
            "WHERE scope = ? AND codes = ? AND literals = ?",
            (scope, json.dumps(list(codes)), json.dumps(list(literals))),
        ).fetchall()
        best: Match | None = None
        for question, embedding, answer in rows:
            similarity = cosine(vector, json.loads(embedding))
            if best is None or similarity > best.similarity:
                best = Match(question, similarity, json.loads(answer))
        return best

    def put(
        self,
        scope: str,
        codes: Sequence[str],
        literals: Sequence[str],
        question: str,
        vector: Sequence[float],
        answer: dict,
    ) -> None:
        """Store one answer."""
        self._db.execute(
            "INSERT INTO answers (scope, codes, literals, question, embedding, answer, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                scope,
                json.dumps(list(codes)),
                json.dumps(list(literals)),
                question,
                json.dumps([round(float(x), 6) for x in vector]),
                json.dumps(answer, ensure_ascii=False),
                time.time(),
            ),
        )
        self._db.commit()

    def count(self) -> int:
        """How many answers are stored."""
        return int(self._db.execute("SELECT COUNT(*) FROM answers").fetchone()[0])

    def scopes(self) -> list[tuple[str, int]]:
        """Each scope and its number of answers."""
        return self._db.execute(
            "SELECT scope, COUNT(*) FROM answers GROUP BY scope ORDER BY scope"
        ).fetchall()

    def clear(self) -> int:
        """Delete every stored answer; returns how many there were."""
        n = self.count()
        self._db.execute("DELETE FROM answers")
        self._db.commit()
        return n

    def close(self) -> None:
        """Close the database."""
        self._db.close()
