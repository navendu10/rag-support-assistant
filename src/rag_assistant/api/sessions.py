"""Demo sessions held in server memory, and a per-session rate limit (Session 16).

A session is created by the demo sign-in (``POST /session``) and identified only by a
random bearer token. The server keeps the signed-in profile, the conversation's thread id
and history, and the drafts it has shown; no request can name a user. The store keeps
only a SHA-256 digest of each token, so the token itself is never stored server-side.

This is **demo sign-in, not authentication**: anyone who can reach the API can pick any
demo profile. It exists so the UI can show per-user access, approval and isolation.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from rag_assistant.agent.graph import new_thread_id
from rag_assistant.schemas import Turn, User

Clock = Callable[[], float]


def token_digest(token: str) -> str:
    """The SHA-256 of ``token``: what the store keys sessions by."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class DemoSession:
    """One signed-in conversation."""

    user: User
    thread_id: str
    last_seen: float
    history: list[Turn] = field(default_factory=list)
    shown_drafts: dict[str, str] = field(default_factory=dict)  # draft id -> hash shown
    chat_times: deque[float] = field(default_factory=deque)

    def remember_draft(self, draft: dict | None) -> None:
        """Record a draft this session was shown, so only this session may decide on it."""
        if draft is not None:
            self.shown_drafts[draft["draft_id"]] = draft["hash"]


class SessionStore:
    """Sessions by token digest, with an idle timeout and a cap on how many exist."""

    def __init__(self, idle_seconds: float, max_sessions: int, clock: Clock = time.monotonic):
        """``clock`` is injectable so tests can move time."""
        self._idle = idle_seconds
        self._max = max_sessions
        self._clock = clock
        self._sessions: dict[str, DemoSession] = {}
        self._lock = threading.Lock()

    def create(self, user: User) -> tuple[str, DemoSession]:
        """Sign ``user`` in: a new random token and a new conversation thread."""
        token = secrets.token_urlsafe(32)
        now = self._clock()
        session = DemoSession(user=user, thread_id=new_thread_id(), last_seen=now)
        with self._lock:
            self._expire(now)
            if len(self._sessions) >= self._max:  # drop the least recently used
                oldest = min(self._sessions, key=lambda k: self._sessions[k].last_seen)
                del self._sessions[oldest]
            self._sessions[token_digest(token)] = session
        return token, session

    def get(self, token: str) -> DemoSession | None:
        """The live session for ``token``, or None (unknown, signed out or idle too long)."""
        now = self._clock()
        with self._lock:
            self._expire(now)
            session = self._sessions.get(token_digest(token))
            if session is not None:
                session.last_seen = now
            return session

    def drop(self, token: str) -> bool:
        """Sign out; True if the session existed."""
        with self._lock:
            return self._sessions.pop(token_digest(token), None) is not None

    def __len__(self) -> int:
        """How many sessions are held (expired ones included until the next access)."""
        return len(self._sessions)

    def _expire(self, now: float) -> None:
        """Forget sessions idle for longer than the timeout (caller holds the lock)."""
        stale = [k for k, s in self._sessions.items() if now - s.last_seen > self._idle]
        for key in stale:
            del self._sessions[key]


class RateLimiter:
    """At most ``requests`` chat messages per session in any ``seconds``-long window."""

    def __init__(self, requests: int, seconds: float, clock: Clock = time.monotonic) -> None:
        """A sliding window per session."""
        self.requests = requests
        self.seconds = seconds
        self._clock = clock

    def check(self, session: DemoSession) -> float | None:
        """Record one request and return None, or the seconds to wait if over the limit."""
        now = self._clock()
        times = session.chat_times
        while times and now - times[0] >= self.seconds:
            times.popleft()
        if len(times) >= self.requests:
            return max(0.0, self.seconds - (now - times[0]))
        times.append(now)
        return None
