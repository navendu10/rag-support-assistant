"""The Streamlit UI (Session 16): a smoke test with Streamlit's AppTest and a fake API,
plus the HTTP client against a mock transport. No network, no model calls."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from rag_assistant.ui.client import ApiClient, ApiError, load_ui_settings

APP = Path(__file__).resolve().parents[2] / "src" / "rag_assistant" / "ui" / "app.py"
DRAFT = {
    "draft_id": "D-0000abcd",
    "kind": "repair",
    "order_id": "VC-10001",
    "customer_id": "cust_uk_01",
    "product_code": "VM-55",
    "region": "UK",
    "reason": "lines on the screen",
    "hash": "c" * 64,
}


class FakeApi:
    """The API as the UI sees it; records every call."""

    def __init__(self) -> None:
        """Nothing called yet."""
        self.calls: list[tuple] = []

    def health(self) -> dict:
        """All checks pass."""
        return {"status": "ok", "checks": {"weaviate": "ok", "index": "ok"}}

    def profiles(self) -> list[dict]:
        """A customer and staff."""
        return [
            {"user_id": "cust_uk_01", "label": "Oliver Bennett: customer, UK"},
            {"user_id": "agent_01", "label": "Support Agent 01: Staff (demo)"},
        ]

    def sign_in(self, profile: str) -> dict:
        """A token for ``profile``."""
        self.calls.append(("sign_in", profile))
        label = next(p["label"] for p in self.profiles() if p["user_id"] == profile)
        return {"token": "tok-123", "profile": {"user_id": profile, "label": label}}

    def sign_out(self, token: str) -> None:
        """Forget the token."""
        self.calls.append(("sign_out", token))

    def chat(self, token: str, message: str) -> dict:
        """A knowledge answer, or a draft when a ticket is asked for."""
        self.calls.append(("chat", token, message))
        drafting = "ticket" in message
        return {
            "answer": "Here is a draft." if drafting else "15 days for opened items [1].",
            "sources": [
                {
                    "number": 1,
                    "doc_id": "returns-uk-2026",
                    "title": "UK returns policy",
                    "section": "Opened items",
                    "trust": "store",
                }
            ],
            "route": "agent" if drafting else "knowledge",
            "route_reason": "rules",
            "cache": None if drafting else "hit",
            "cache_hit": not drafting,
            "timings_ms": {"total": 2500.0},
            "pending_draft": DRAFT if drafting else None,
            "trace_id": "0af7651916cd43dd8448eb211c80319c",
        }

    def approve(self, token: str, draft_id: str, draft_hash: str) -> dict:
        """Submitted."""
        self.calls.append(("approve", token, draft_id, draft_hash))
        return {"status": "submitted", "text": "Ticket T-1 is submitted.", "ticket_id": "T-1"}

    def reject(self, token: str, draft_id: str) -> dict:
        """Discarded."""
        self.calls.append(("reject", token, draft_id))
        return {"status": "rejected", "text": "The draft was discarded."}


def start(api: FakeApi) -> AppTest:
    """The app with ``api`` as its client, run once."""
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.session_state["api_client"] = api
    at.session_state["phoenix_url"] = "http://localhost:6006"
    return at.run()


def texts(at: AppTest) -> str:
    """Every markdown, caption, info and badge text on the page, joined."""
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [i.value for i in at.info] + [s.value for s in at.success]
    return "\n".join(parts)


def test_signed_out_page_shows_the_demo_note_and_picker() -> None:
    """Before sign-in: the demo warning, both profiles (staff marked), and no chat box."""
    at = start(FakeApi())
    assert not at.exception
    assert "Demo sign-in, not real authentication" in texts(at)
    assert at.selectbox[0].options == [
        "Oliver Bennett: customer, UK",
        "Support Agent 01: Staff (demo)",
    ]
    assert len(at.chat_input) == 0
    assert "API health: ok" in texts(at)


def test_chat_shows_answer_badges_sources_and_trace_link() -> None:
    """Sign in, ask, and see the reply with its route, cache and time, its sources and
    its Phoenix link. Only the token is sent, never a user id."""
    api = FakeApi()
    at = start(api)
    at.button(key="sign_in").click().run()
    assert ("sign_in", "cust_uk_01") in api.calls
    at.chat_input[0].set_value("Can I return opened headphones?").run()
    assert not at.exception
    assert api.calls[-1] == ("chat", "tok-123", "Can I return opened headphones?")
    page = texts(at)
    assert "15 days for opened items [1]." in page
    assert "UK returns policy" in page
    assert "/redirects/traces/0af7651916cd43dd8448eb211c80319c" in page
    for badge in (
        ":blue-badge[route: knowledge base]",
        ":green-badge[cache: hit]",
        ":orange-badge[2.5 s]",
    ):  # st.badge renders as badge markdown
        assert badge in page


def test_draft_card_approve_sends_the_hash_shown() -> None:
    """A draft gets a card; Approve sends its id and hash, and the card goes away."""
    api = FakeApi()
    at = start(api)
    at.button(key="sign_in").click().run()
    at.chat_input[0].set_value("Please draft a repair ticket").run()
    assert "Ticket draft waiting for your approval" in [s.value for s in at.subheader]
    assert "lines on the screen" in texts(at)
    at.button(key="approve").click().run()
    assert api.calls[-1] == ("approve", "tok-123", "D-0000abcd", "c" * 64)
    assert "Ticket T-1 is submitted." in texts(at)
    assert not [s for s in at.subheader if "draft" in s.value.lower()]


def test_draft_card_reject() -> None:
    """Reject discards the draft through the API."""
    api = FakeApi()
    at = start(api)
    at.button(key="sign_in").click().run()
    at.chat_input[0].set_value("ticket please").run()
    at.button(key="reject").click().run()
    assert api.calls[-1] == ("reject", "tok-123", "D-0000abcd")
    assert "The draft was discarded." in texts(at)


def test_sign_out_returns_to_the_picker() -> None:
    """Sign out calls the API and clears the conversation."""
    api = FakeApi()
    at = start(api)
    at.button(key="sign_in").click().run()
    at.button(key="sign_out").click().run()
    assert ("sign_out", "tok-123") in api.calls
    assert len(at.chat_input) == 0 and at.selectbox


def test_client_sends_the_token_and_maps_errors() -> None:
    """The bearer token goes in the header; API errors become ``ApiError``."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/chat":
            return httpx.Response(429, json={"error": "too many messages", "request_id": "r"})
        return httpx.Response(200, json=[])

    api = ApiClient("http://api.test", 5, transport=httpx.MockTransport(handler))
    assert api.drafts("tok-1") == []
    assert seen[-1].headers["Authorization"] == "Bearer tok-1"
    with pytest.raises(ApiError) as caught:
        api.chat("tok-1", "hi")
    assert (caught.value.status, caught.value.message) == (429, "too many messages")


def test_client_unreachable_api() -> None:
    """A connection failure is status 0 with a safe message."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    api = ApiClient("http://api.test", 5, transport=httpx.MockTransport(handler))
    with pytest.raises(ApiError) as caught:
        api.profiles()
    assert caught.value.status == 0 and "isn't reachable" in caught.value.message


def test_ui_settings_need_no_key() -> None:
    """The UI reads only the ``ui:`` block; it listens on this machine and calls the API."""
    cfg = load_ui_settings()
    assert cfg.host == "127.0.0.1" and cfg.api_url.startswith("http://127.0.0.1")
