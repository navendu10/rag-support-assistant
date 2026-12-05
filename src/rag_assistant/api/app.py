"""The FastAPI service in front of v12 (Session 16). See docs/architecture.md and ADR 0013.

Endpoints (all JSON; every one but the first three needs ``Authorization: Bearer <token>``):

- ``GET /health``: the checks in ``api/health.py``; 200 when all pass, else 503.
- ``GET /profiles``: the demo profiles the UI's picker offers.
- ``POST /session``: demo sign-in, ``{"profile": "cust_uk_01"}`` -> a random token.
- ``DELETE /session``: sign out.
- ``POST /chat``: ``{"message": "..."}`` -> answer, sources, route, cache, timings, the
  pending draft (if any) and the trace id (when tracing is on).
- ``GET /drafts``: the draft waiting in this session's conversation (zero or one).
- ``POST /drafts/{draft_id}/approve``: ``{"hash": "..."}``, the hash shown with the draft.
- ``POST /drafts/{draft_id}/reject``.

**Identity comes only from the session.** Only the sign-in names a profile. Every other
request model refuses unknown fields, so no user, customer or account id can be passed.
A decision on a draft this session was never shown is answered exactly like one on a draft
that doesn't exist (404), so draft ids can't be probed, and the v9 checks (hash, owner,
eligibility, duplicates, daily limit) still run on approval.

**Errors** are ``{"error": ..., "request_id": ...}``. They never include a stack trace,
an exception message or a submitted value; details go to the server log with every
configured secret redacted.

Run it with ``python scripts/run_app.py`` (API and UI) or ``python -m rag_assistant.api``.
"""

from __future__ import annotations

import logging
import threading
import traceback
import uuid
from collections.abc import Iterator, Sequence
from contextlib import asynccontextmanager
from typing import Any, Protocol

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException as StarletteHTTPException

from rag_assistant.api.health import HealthCheck
from rag_assistant.api.models import (
    ChatOut,
    ChatRequest,
    Decision,
    DecisionOut,
    DraftOut,
    HealthOut,
    Profile,
    SessionOut,
    SignIn,
    SourceOut,
)
from rag_assistant.api.sessions import DemoSession, RateLimiter, SessionStore
from rag_assistant.config import ApiSettings
from rag_assistant.schemas import Turn, User
from rag_assistant.tracing.redact import redact_value
from rag_assistant.tracing.spans import span

log = logging.getLogger("rag_assistant.api")


class Backend(Protocol):
    """What the API needs from the pipeline (``RoutedPipeline`` in production)."""

    def answer(
        self,
        question: str,
        user: User | None = None,
        history: Sequence[Turn] = (),
        retrieve_k: int | None = None,
        thread_id: str | None = None,
    ) -> Any:
        """Answer ``question`` for ``user`` on ``thread_id``."""

    def pending(self, thread_id: str, user: User) -> dict | None:
        """The draft waiting on ``thread_id``, or None."""

    def approve(self, thread_id: str, user: User, draft_id: str, draft_hash: str) -> Any:
        """Approve and submit the draft."""

    def reject(self, thread_id: str, user: User, draft_id: str) -> Any:
        """Discard the draft."""


def profile_label(user: User) -> str:
    """How the UI's picker names a profile; staff are marked as a demo."""
    if user.role == "agent":
        return f"{user.name}: Staff (demo)"
    return f"{user.name}: customer, {user.region}"


def profile_of(user: User) -> Profile:
    """The display fields of ``user``."""
    return Profile(
        user_id=user.user_id,
        name=user.name,
        role=user.role,
        region=user.region,
        label=profile_label(user),
    )


def draft_out(draft: dict | None) -> DraftOut | None:
    """A draft as shown to its user (the thread id and author stay server-side)."""
    if draft is None:
        return None
    return DraftOut(**{k: draft.get(k) for k in DraftOut.model_fields})


def trace_id_of(current: Any) -> str | None:
    """The OpenTelemetry trace id of a recording span, as 32 hex digits, else None."""
    if not current.is_recording():
        return None
    trace_id = current.get_span_context().trace_id
    return f"{trace_id:032x}" if trace_id else None


def error(status: int, message: str, request_id: str, headers: dict | None = None) -> JSONResponse:
    """The one error shape: a message and a request id, nothing else."""
    return JSONResponse(
        {"error": message, "request_id": request_id}, status_code=status, headers=headers
    )


def create_app(
    backend: Backend | Iterator[Backend],
    users: Sequence[User],
    cfg: ApiSettings,
    health: HealthCheck,
    secrets: Sequence[str] = (),
    sessions: SessionStore | None = None,
    limiter: RateLimiter | None = None,
) -> FastAPI:
    """Build the app around ``backend``.

    ``backend`` is either the pipeline itself (tests) or a generator that yields it and
    closes it afterwards (production; it is opened when the app starts). ``secrets`` are
    redacted from anything the error handler logs.
    """
    profiles = {u.user_id: u for u in users}
    sessions = sessions or SessionStore(cfg.session_idle_minutes * 60, cfg.max_sessions)
    limiter = limiter or RateLimiter(cfg.chat_rate.requests, cfg.chat_rate.seconds)
    pipeline_lock = threading.Lock()  # one answer at a time: a demo on the free tier
    opened = isinstance(backend, Iterator)
    holder: dict[str, Backend] = {} if opened else {"backend": backend}  # type: ignore[dict-item]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        if not opened:
            yield
            return
        holder["backend"] = next(backend)  # type: ignore[arg-type]
        threading.Thread(target=health.report, daemon=True).start()  # warm the cache
        try:
            yield
        finally:
            backend.close()  # type: ignore[union-attr]

    app = FastAPI(
        title="VoltCart support assistant API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.ui_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )
    bearer = HTTPBearer(auto_error=False)

    def request_id() -> str:
        return uuid.uuid4().hex[:12]

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "request refused"
        return error(exc.status_code, message, request_id(), getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field locations and messages only: never the submitted values.
        fields = sorted({".".join(str(p) for p in e.get("loc", ())[1:]) for e in exc.errors()})
        return error(
            422, f"invalid request: {', '.join(f for f in fields if f) or 'body'}", request_id()
        )

    @app.exception_handler(Exception)
    async def crashed(_: Request, exc: Exception) -> JSONResponse:
        rid = request_id()
        lines = "".join(traceback.format_exception(exc)).splitlines()
        detail = "\n".join(redact_value(line, list(secrets)) for line in lines)
        log.error("request %s failed:\n%s", rid, detail)
        return error(500, "internal error", rid)

    def current(
        creds: HTTPAuthorizationCredentials | None = Depends(bearer),  # noqa: B008
    ) -> tuple[str, DemoSession]:
        session = sessions.get(creds.credentials) if creds is not None else None
        if creds is None or session is None:
            raise HTTPException(401, "sign in first (unknown or expired session)")
        return creds.credentials, session

    def the_backend() -> Backend:
        return holder["backend"]

    @app.get("/health", response_model=HealthOut)
    def get_health() -> JSONResponse:
        report = health.report()
        body = HealthOut(
            status="ok" if report.ok else "degraded",
            checks=report.checks,
            checked_seconds_ago=health.age(report),
        )
        return JSONResponse(body.model_dump(), status_code=200 if report.ok else 503)

    @app.get("/profiles", response_model=list[Profile])
    def get_profiles() -> list[Profile]:
        return [profile_of(u) for u in users]

    @app.post("/session", response_model=SessionOut, status_code=201)
    def sign_in(body: SignIn) -> SessionOut:
        user = profiles.get(body.profile)
        if user is None:
            raise HTTPException(404, "no such demo profile")
        token, _ = sessions.create(user)
        return SessionOut(token=token, profile=profile_of(user))

    @app.delete("/session", status_code=204)
    def sign_out(auth: tuple[str, DemoSession] = Depends(current)) -> None:  # noqa: B008
        sessions.drop(auth[0])

    @app.post("/chat", response_model=ChatOut)
    def chat(body: ChatRequest, auth: tuple[str, DemoSession] = Depends(current)) -> ChatOut:  # noqa: B008
        session = auth[1]
        if len(body.message) > cfg.max_message_chars:
            raise HTTPException(413, f"message longer than {cfg.max_message_chars} characters")
        wait = limiter.check(session)
        if wait is not None:
            raise HTTPException(
                429, "too many messages; wait a moment", {"Retry-After": str(int(wait) + 1)}
            )
        pipeline = the_backend()
        with pipeline_lock, span("api.chat", "CHAIN", **{"input.value": body.message}) as sp:
            answer = pipeline.answer(
                body.message, session.user, list(session.history), thread_id=session.thread_id
            )
            trace_id = trace_id_of(sp)
            pending = pipeline.pending(session.thread_id, session.user)
        session.history += [
            Turn(role="user", content=body.message),
            Turn(role="assistant", content=answer.text),
        ]
        session.remember_draft(pending)
        return ChatOut(
            answer=answer.text,
            sources=[SourceOut(**vars(s)) for s in answer.sources],
            route=answer.route,
            route_reason=answer.route_reason,
            cache=answer.cache,
            cache_hit=(answer.cache or "").startswith("hit"),  # "hit (0.981)"
            timings_ms=answer.timings_ms,
            pending_draft=draft_out(pending),
            trace_id=trace_id,
        )

    @app.get("/drafts", response_model=list[DraftOut])
    def drafts(auth: tuple[str, DemoSession] = Depends(current)) -> list[DraftOut]:  # noqa: B008
        session = auth[1]
        with pipeline_lock:
            pending = the_backend().pending(session.thread_id, session.user)
        session.remember_draft(pending)
        shown = draft_out(pending)
        return [] if shown is None else [shown]

    def shown_draft(session: DemoSession, draft_id: str) -> None:
        if draft_id not in session.shown_drafts:  # the same answer as for a missing id
            raise HTTPException(404, "no such draft in this session")

    @app.post("/drafts/{draft_id}/approve", response_model=DecisionOut)
    def approve(
        draft_id: str,
        body: Decision,
        auth: tuple[str, DemoSession] = Depends(current),  # noqa: B008
    ) -> DecisionOut:
        session = auth[1]
        shown_draft(session, draft_id)
        with pipeline_lock:
            result = the_backend().approve(session.thread_id, session.user, draft_id, body.hash)
        return decision_out(result)

    @app.post("/drafts/{draft_id}/reject", response_model=DecisionOut)
    def reject(draft_id: str, auth: tuple[str, DemoSession] = Depends(current)) -> DecisionOut:  # noqa: B008
        session = auth[1]
        shown_draft(session, draft_id)
        with pipeline_lock:
            result = the_backend().reject(session.thread_id, session.user, draft_id)
        return decision_out(result)

    return app


def decision_out(result: Any) -> DecisionOut:
    """An ``ApprovalResult`` as the response body."""
    ticket = result.ticket or {}
    return DecisionOut(
        status=result.status,
        text=result.text,
        ticket_id=ticket.get("ticket_id"),
        reason=result.reason,
    )
