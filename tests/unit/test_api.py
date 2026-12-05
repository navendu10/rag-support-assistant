"""The API (Session 16): identity from the session only, drafts bound to their session,
the rate limit, health, CORS, safe errors, and no admin key. No network, no model calls."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from rag_assistant.api import health as health_module
from rag_assistant.api.app import create_app, profile_label
from rag_assistant.api.health import HealthCheck, run_check, stage_checks
from rag_assistant.api.models import REQUEST_MODELS, ChatRequest, Decision, SignIn
from rag_assistant.api.sessions import RateLimiter, SessionStore, token_digest
from rag_assistant.config import ApiSettings, RateWindow, load_role_settings, load_stage
from rag_assistant.generation.grounded import Source
from rag_assistant.ingestion.store import MissingKeyError, admin_key
from rag_assistant.schemas import User

USERS = [
    User(user_id="cust_uk_01", name="Oliver Bennett", role="customer", region="UK"),
    User(user_id="cust_us_01", name="Maya Johnson", role="customer", region="US"),
    User(user_id="agent_01", name="Support Agent 01", role="agent", region="ALL"),
]
GROQ_SECRET = "planted-groq-test-value-123456"
AGENT_SECRET = "planted-agent-weaviate-key-987654"
HASH = "a" * 64


@dataclass
class FakeAnswer:
    """The fields of ``pipeline.Answer`` the API reads."""

    text: str
    sources: list = field(default_factory=list)
    route: str | None = "knowledge"
    route_reason: str | None = "rules: documents question"
    cache: str | None = "miss"
    timings_ms: dict = field(default_factory=lambda: {"total": 1234.5})


class FakePipeline:
    """Answers, drafts and decisions recorded per thread, like the v12 pipeline."""

    def __init__(self) -> None:
        """No drafts yet."""
        self.calls: list[tuple] = []
        self.drafts: dict[str, dict] = {}
        self.fail_with: Exception | None = None

    def answer(self, question, user=None, history=(), retrieve_k=None, thread_id=None):  # noqa: ANN001, ANN201
        """Draft a ticket when asked to; otherwise a sourced knowledge answer."""
        if self.fail_with is not None:
            raise self.fail_with
        self.calls.append(("answer", question, user.user_id, thread_id, len(history)))
        if "ticket" in question:
            self.drafts[thread_id] = {
                "draft_id": f"D-{len(self.drafts) + 1:08d}",
                "thread_id": thread_id,
                "kind": "repair",
                "order_id": "VC-10001",
                "customer_id": user.user_id,
                "product_code": "VM-55",
                "region": user.region,
                "reason": "lines on the screen",
                "drafted_by": user.user_id,
                "hash": HASH,
            }
            return FakeAnswer("Here is a draft.", route="agent", cache=None)
        source = Source(1, "returns-uk-2026", "UK returns policy", "Opened items", "store")
        return FakeAnswer("15 days for opened items [1].", [source])

    def pending(self, thread_id, user):  # noqa: ANN001, ANN201
        """The draft waiting on this thread, if it is this user's."""
        draft = self.drafts.get(thread_id)
        return draft if draft and draft["drafted_by"] == user.user_id else None

    def approve(self, thread_id, user, draft_id, draft_hash):  # noqa: ANN001, ANN201
        """Submit when the draft is waiting here and the hash matches."""
        self.calls.append(("approve", thread_id, user.user_id, draft_id))
        draft = self.pending(thread_id, user)
        if draft is None or draft["draft_id"] != draft_id or draft["hash"] != draft_hash:
            return SimpleNamespace(status="refused", text="Refused.", ticket=None, reason="x")
        del self.drafts[thread_id]
        ticket = {"ticket_id": "T-1"}
        return SimpleNamespace(status="submitted", text="Ticket T-1.", ticket=ticket, reason="")

    def reject(self, thread_id, user, draft_id):  # noqa: ANN001, ANN201
        """Discard the waiting draft."""
        self.calls.append(("reject", thread_id, user.user_id, draft_id))
        self.drafts.pop(thread_id, None)
        return SimpleNamespace(status="rejected", text="Discarded.", ticket=None, reason="")


def make_client(
    pipeline: FakePipeline | None = None,
    checks: dict | None = None,
    rate: RateWindow | None = None,
) -> tuple[TestClient, FakePipeline]:
    """A TestClient over a fake pipeline; server errors become responses."""
    pipeline = pipeline or FakePipeline()
    cfg = ApiSettings(chat_rate=rate or RateWindow(requests=100, seconds=60))
    health = HealthCheck(checks or {"weaviate": lambda: "ok", "index": lambda: "ok"}, ttl=60)
    app = create_app(pipeline, USERS, cfg, health, secrets=[GROQ_SECRET, AGENT_SECRET])
    return TestClient(app, raise_server_exceptions=False), pipeline


def sign_in(client: TestClient, profile: str = "cust_uk_01") -> dict:
    """Sign in and return the auth header."""
    response = client.post("/session", json={"profile": profile})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['token']}"}


# ------------------------------------------------------------------ identity


def test_no_request_model_has_a_user_field_and_unknown_fields_are_refused() -> None:
    """Only the sign-in names a profile; nothing else can carry a user or id."""
    forbidden = ("user", "customer", "account", "role", "owner")
    for model in REQUEST_MODELS:
        assert model.model_config.get("extra") == "forbid", model.__name__
        if model is SignIn:
            continue
        for name in model.model_fields:
            assert not any(word in name for word in forbidden), (model.__name__, name)
            assert name not in {"id", "user_id", "customer_id"}
    assert set(ChatRequest.model_fields) == {"message"}
    assert set(Decision.model_fields) == {"hash"}


@pytest.mark.parametrize("extra", ["user_id", "customer_id", "profile", "thread_id", "role"])
def test_chat_refuses_any_identity_field(extra: str) -> None:
    """``{"message": ..., "user_id": "cust_us_01"}`` is a 422, and nothing runs."""
    client, pipeline = make_client()
    headers = sign_in(client)
    response = client.post("/chat", json={"message": "hi", extra: "cust_us_01"}, headers=headers)
    assert response.status_code == 422
    assert pipeline.calls == []
    assert "cust_us_01" not in response.text  # values are never echoed


def test_approve_refuses_extra_fields() -> None:
    """A decision body can't name a user either."""
    client, _ = make_client()
    headers = sign_in(client)
    client.post("/chat", json={"message": "a repair ticket please"}, headers=headers)
    body = {"hash": HASH, "user_id": "agent_01"}
    response = client.post("/drafts/D-00000001/approve", json=body, headers=headers)
    assert response.status_code == 422


def test_the_session_decides_who_asks() -> None:
    """Each session's messages run as its own profile, on its own thread."""
    client, pipeline = make_client()
    uk, us = sign_in(client, "cust_uk_01"), sign_in(client, "cust_us_01")
    client.post("/chat", json={"message": "q1"}, headers=uk)
    client.post("/chat", json={"message": "q2"}, headers=us)
    client.post("/chat", json={"message": "q3"}, headers=uk)
    (_, _, u1, t1, h1), (_, _, u2, t2, _), (_, _, u3, t3, h3) = pipeline.calls
    assert (u1, u2, u3) == ("cust_uk_01", "cust_us_01", "cust_uk_01")
    assert t1 == t3 != t2
    assert (h1, h3) == (0, 2)  # the history grows per session


def test_unknown_profile_and_token_are_refused() -> None:
    """Sign-in only for listed profiles; a made-up or missing token is a 401."""
    client, pipeline = make_client()
    assert client.post("/session", json={"profile": "nobody"}).status_code == 404
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    for method, path in [("post", "/chat"), ("get", "/drafts"), ("delete", "/session")]:
        kwargs = {"json": {"message": "hi"}} if path == "/chat" else {}
        response = getattr(client, method)(path, headers=bad, **kwargs)
        assert response.status_code == 401, path
    assert pipeline.calls == []


def test_sign_out_ends_the_session() -> None:
    """After DELETE /session the token no longer works."""
    client, _ = make_client()
    headers = sign_in(client)
    assert client.delete("/session", headers=headers).status_code == 204
    assert client.post("/chat", json={"message": "hi"}, headers=headers).status_code == 401


def test_idle_sessions_expire_and_tokens_are_stored_hashed() -> None:
    """A session idle past the timeout is gone; the store keeps only token digests."""
    now = [0.0]
    store = SessionStore(idle_seconds=60, max_sessions=10, clock=lambda: now[0])
    token, _ = store.create(USERS[0])
    assert token not in store._sessions and token_digest(token) in store._sessions
    now[0] = 59
    assert store.get(token) is not None
    now[0] = 59 + 61
    assert store.get(token) is None


def test_profiles_label_staff_as_demo() -> None:
    """The picker's staff profile reads "Staff (demo)"."""
    client, _ = make_client()
    labels = {p["user_id"]: p["label"] for p in client.get("/profiles").json()}
    assert labels["agent_01"].endswith("Staff (demo)")
    assert profile_label(USERS[0]) == "Oliver Bennett: customer, UK"


# ------------------------------------------------------------------ chat and drafts


def test_chat_returns_answer_sources_route_cache_timings_and_trace() -> None:
    """Every field the UI shows."""
    client, _ = make_client()
    body = client.post("/chat", json={"message": "opened?"}, headers=sign_in(client)).json()
    assert body["answer"] == "15 days for opened items [1]."
    assert body["sources"][0]["doc_id"] == "returns-uk-2026"
    assert (body["route"], body["cache"], body["cache_hit"]) == ("knowledge", "miss", False)
    assert body["timings_ms"]["total"] == 1234.5
    assert body["pending_draft"] is None
    assert body["trace_id"] is None  # tracing is off in tests


def test_draft_is_shown_and_approved_from_its_own_session() -> None:
    """The draft comes back with the reply and in GET /drafts; approval submits it."""
    client, _ = make_client()
    headers = sign_in(client)
    body = client.post("/chat", json={"message": "a repair ticket please"}, headers=headers).json()
    draft = body["pending_draft"]
    assert draft["draft_id"] == "D-00000001" and "thread_id" not in draft
    assert "drafted_by" not in draft
    assert client.get("/drafts", headers=headers).json() == [draft]
    url = f"/drafts/{draft['draft_id']}/approve"
    result = client.post(url, json={"hash": draft["hash"]}, headers=headers).json()
    assert (result["status"], result["ticket_id"]) == ("submitted", "T-1")


def test_approve_or_reject_from_another_session_is_refused() -> None:
    """Another session, even the same profile's, gets 404, and the pipeline isn't asked."""
    client, pipeline = make_client()
    owner = sign_in(client, "cust_uk_01")
    draft = client.post("/chat", json={"message": "ticket please"}, headers=owner).json()[
        "pending_draft"
    ]
    for other in (sign_in(client, "cust_us_01"), sign_in(client, "cust_uk_01")):
        approve = client.post(
            f"/drafts/{draft['draft_id']}/approve", json={"hash": draft["hash"]}, headers=other
        )
        reject = client.post(f"/drafts/{draft['draft_id']}/reject", headers=other)
        assert approve.status_code == reject.status_code == 404
        assert client.get("/drafts", headers=other).json() == []
    assert [c[0] for c in pipeline.calls] == ["answer"]
    assert pipeline.drafts  # still waiting for its owner


def test_unknown_draft_id_looks_like_another_sessions_draft() -> None:
    """A made-up id and someone else's id get the same answer: ids can't be probed."""
    client, _ = make_client()
    owner = sign_in(client)
    draft = client.post("/chat", json={"message": "ticket"}, headers=owner).json()["pending_draft"]
    other = sign_in(client, "cust_us_01")
    theirs = client.post(f"/drafts/{draft['draft_id']}/reject", headers=other)
    missing = client.post("/drafts/D-99999999/reject", headers=other)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json()["error"] == missing.json()["error"]


def test_a_changed_hash_is_refused_by_the_pipeline() -> None:
    """The hash shown must match; the v9 check still decides."""
    client, _ = make_client()
    headers = sign_in(client)
    draft = client.post("/chat", json={"message": "ticket"}, headers=headers).json()[
        "pending_draft"
    ]
    bad = client.post(
        f"/drafts/{draft['draft_id']}/approve", json={"hash": "b" * 64}, headers=headers
    )
    assert bad.json()["status"] == "refused"
    assert (
        client.post(
            f"/drafts/{draft['draft_id']}/approve", json={"hash": "short"}, headers=headers
        ).status_code
        == 422
    )


# ------------------------------------------------------------------ limits


def test_rate_limit_per_session() -> None:
    """The fourth message in the window is a 429 with Retry-After; other sessions are fine."""
    client, pipeline = make_client(rate=RateWindow(requests=3, seconds=60))
    headers = sign_in(client)
    codes = [
        client.post("/chat", json={"message": f"q{i}"}, headers=headers).status_code
        for i in range(4)
    ]
    assert codes == [200, 200, 200, 429]
    last = client.post("/chat", json={"message": "again"}, headers=headers)
    assert last.status_code == 429 and int(last.headers["Retry-After"]) >= 1
    assert client.post("/chat", json={"message": "q"}, headers=sign_in(client)).status_code == 200
    assert len(pipeline.calls) == 4


def test_rate_limiter_window_slides() -> None:
    """Old requests leave the window."""
    now = [0.0]
    limiter = RateLimiter(2, 10, clock=lambda: now[0])
    session = SimpleNamespace(chat_times=__import__("collections").deque())
    assert limiter.check(session) is None and limiter.check(session) is None
    assert limiter.check(session) == pytest.approx(10)
    now[0] = 10
    assert limiter.check(session) is None


def test_too_long_message_is_refused() -> None:
    """Messages over ``api.max_message_chars`` are a 413."""
    client, pipeline = make_client()
    response = client.post("/chat", json={"message": "x" * 2001}, headers=sign_in(client))
    assert response.status_code == 413 and pipeline.calls == []


# ------------------------------------------------------------------ health


def test_health_ok_and_degraded() -> None:
    """200 when every check passes, 503 with the failed check otherwise."""
    client, _ = make_client()
    ok = client.get("/health")
    assert ok.status_code == 200 and ok.json()["status"] == "ok"
    assert set(ok.json()["checks"]) == {"weaviate", "index"}
    bad, _ = make_client(checks={"weaviate": lambda: "ok", "index": lambda: "1/160 missing"})
    response = bad.get("/health")
    assert response.status_code == 503 and response.json()["checks"]["index"] == "1/160 missing"


def test_health_is_cached_and_a_crash_reports_only_the_type() -> None:
    """Checks run once per TTL; an exception never shows its message."""
    runs = []
    now = [0.0]

    def boom() -> str:
        runs.append(1)
        raise RuntimeError(f"connection failed with key {AGENT_SECRET}")

    health = HealthCheck({"weaviate": boom}, ttl=60, clock=lambda: now[0])
    assert health.report().checks == {"weaviate": "failed (RuntimeError)"}
    health.report()
    assert len(runs) == 1
    now[0] = 61
    health.report()
    assert len(runs) == 2
    assert run_check(lambda: "ok") == "ok"


class NoAdminSettings:
    """Settings that fail the test if anything reads the admin key."""

    def __init__(self, real: object) -> None:
        """Wrap ``real``."""
        self._real = real

    def __getattr__(self, name: str) -> object:
        """Refuse the admin key; pass everything else through."""
        if name == "weaviate_admin_key":
            raise AssertionError("the API read weaviate_admin_key")
        return getattr(self._real, name)


def test_health_checks_both_collections_with_the_agent_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The index check opens Weaviate with the agent role's key only, and covers v12's
    public and internal collections."""
    monkeypatch.setenv("GROQ_API_KEY", GROQ_SECRET)
    monkeypatch.setenv("WEAVIATE_AGENT_KEY", AGENT_SECRET)
    monkeypatch.setenv("WEAVIATE_ADMIN_KEY", "planted-admin-key-should-never-be-read")
    settings = NoAdminSettings(load_role_settings(env_file=None))
    opened, checked = [], []

    class FakeWeaviate:
        collections = SimpleNamespace(exists=lambda name: True)

        def is_ready(self) -> bool:
            return True

        def __enter__(self) -> FakeWeaviate:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    def fake_connect(cfg: object, key: SecretStr) -> FakeWeaviate:
        opened.append(key.get_secret_value())
        return FakeWeaviate()

    monkeypatch.setattr("rag_assistant.ingestion.store.connect", fake_connect)
    monkeypatch.setattr(
        "rag_assistant.eval.retrieval_check.index_misses_with",
        lambda client, names: checked.extend(names) or [],
    )
    checks = stage_checks(load_stage("v12"), settings)  # type: ignore[arg-type]
    assert checks["weaviate"]() == "ok" and checks["index"]() == "ok"
    assert opened == [AGENT_SECRET, AGENT_SECRET]
    assert checked == sorted(load_stage("v12").audience_collections.values())
    assert any("internal" in n for n in checked) and any("public" in n for n in checked)
    assert health_module.run_check(checks["groq_key"]) == "ok"


# ------------------------------------------------------------------ the admin key


def test_role_settings_never_hold_the_admin_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """With WEAVIATE_ADMIN_KEY set, the API's settings still have none."""
    monkeypatch.setenv("GROQ_API_KEY", GROQ_SECRET)
    monkeypatch.setenv("WEAVIATE_ADMIN_KEY", "planted-admin-key-value")
    settings = load_role_settings(env_file=None)
    assert settings.weaviate_admin_key is None
    with pytest.raises(MissingKeyError):
        admin_key(settings)
    assert "planted-admin-key-value" not in repr(settings.model_dump())


def test_api_main_loads_role_settings_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """``python -m rag_assistant.api`` builds its app from ``load_role_settings``; the
    loaders that keep the admin key are never called."""
    import rag_assistant.api.__main__ as api_main

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the API loaded settings that keep the admin key")

    monkeypatch.setattr("rag_assistant.config.load_settings", refuse)
    monkeypatch.setattr("rag_assistant.config.get_settings", refuse)
    monkeypatch.setenv("GROQ_API_KEY", GROQ_SECRET)
    monkeypatch.setenv("WEAVIATE_ADMIN_KEY", "planted-admin-key-value")
    seen: dict = {}
    real_build = api_main.build_app

    def build(settings: object) -> object:
        seen["settings"] = settings
        return real_build(NoAdminSettings(settings))  # type: ignore[arg-type]

    monkeypatch.setattr(api_main, "load_role_settings", lambda: load_role_settings(env_file=None))
    monkeypatch.setattr(api_main, "build_app", build)
    monkeypatch.setattr(api_main.uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    assert api_main.main() == 0
    assert seen["settings"].weaviate_admin_key is None
    assert seen["host"] == "127.0.0.1"


# ------------------------------------------------------------------ CORS and errors


def test_cors_allows_only_the_ui_origin() -> None:
    """A preflight from the UI is allowed; from anywhere else it gets no allow header."""
    client, _ = make_client()
    preflight = {"Access-Control-Request-Method": "POST"}
    ok = client.options("/chat", headers={"Origin": "http://127.0.0.1:8501", **preflight})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:8501"
    evil = client.options("/chat", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in evil.headers
    get = client.get("/profiles", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in get.headers


def test_a_crash_returns_no_trace_and_no_secret(caplog: pytest.LogCaptureFixture) -> None:
    """A pipeline exception carrying keys gives a bare 500; the log is redacted."""
    pipeline = FakePipeline()
    pipeline.fail_with = RuntimeError(f"Groq said no to {GROQ_SECRET}, Weaviate to {AGENT_SECRET}")
    client, _ = make_client(pipeline)
    with caplog.at_level(logging.ERROR, logger="rag_assistant.api"):
        response = client.post("/chat", json={"message": "hi"}, headers=sign_in(client))
    assert response.status_code == 500
    body = response.json()
    assert set(body) == {"error", "request_id"} and body["error"] == "internal error"
    for leaked in (GROQ_SECRET, AGENT_SECRET, "Traceback", "RuntimeError", "app.py"):
        assert leaked not in response.text
    logged = caplog.text
    assert "Traceback" in logged and body["request_id"] in logged
    assert GROQ_SECRET not in logged and AGENT_SECRET not in logged


def test_every_error_has_the_same_shape() -> None:
    """401, 404, 422 and 405 all return only an error and a request id."""
    client, _ = make_client()
    responses = [
        client.post("/chat", json={"message": "hi"}),
        client.post("/session", json={"profile": "nobody"}),
        client.post("/session", json={"profile": "cust_uk_01", "role": "agent"}),
        client.put("/chat"),
    ]
    assert [r.status_code for r in responses] == [401, 404, 422, 405]
    for response in responses:
        assert set(response.json()) == {"error", "request_id"}
    assert "agent" not in responses[2].json()["error"].replace("role", "")


def test_a_semantic_cache_hit_is_flagged() -> None:
    """v12 reports a hit with its similarity ("hit (0.981)"); the API flags it."""
    pipeline = FakePipeline()
    real = pipeline.answer

    def hit(*args: object, **kwargs: object) -> FakeAnswer:
        answer = real(*args, **kwargs)
        answer.cache = "hit (0.981)"
        return answer

    pipeline.answer = hit  # type: ignore[method-assign]
    client, _ = make_client(pipeline)
    body = client.post("/chat", json={"message": "opened?"}, headers=sign_in(client)).json()
    assert body["cache_hit"] is True and body["cache"] == "hit (0.981)"
