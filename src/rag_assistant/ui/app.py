"""The Streamlit UI (Session 16): a demo chat with the v12 assistant, through the API only.

Run with ``python scripts/run_app.py`` (API and UI together), or on its own:
``streamlit run src/rag_assistant/ui/app.py --server.address 127.0.0.1``.

- **Sidebar:** the demo profile picker, sign in and out, and the API's health. A banner
  says plainly that this is demo sign-in, not real authentication.
- **Chat:** each reply shows its route, the semantic cache's outcome and the total time
  as badges, the cited sources in an expander, and a link to its Phoenix trace when
  tracing is on.
- **Draft card:** a ticket draft waiting for approval, with Approve and Reject buttons.
  Only these buttons decide on a draft; typing "I approve" in the chat does not.

The page holds only the session token, never a user id: the API knows who is signed in.
Tests replace the client with ``st.session_state["api_client"]``.
"""

from __future__ import annotations

import contextlib
from typing import Any

import streamlit as st

from rag_assistant.ui.client import ApiClient, ApiError, load_ui_settings

ROUTE_LABELS = {
    "knowledge": "knowledge base",
    "agent": "agent",
    "agent_search_first": "agent, search first",
}
DEMO_NOTE = (
    "**Demo sign-in, not real authentication.** Pick a fictional profile to see what that "
    "customer or staff member may access. Anyone who can reach this page can pick any profile."
)


def client() -> Any:
    """The API client for this browser session (a fake one in tests)."""
    if "api_client" not in st.session_state:
        cfg = load_ui_settings()
        st.session_state["api_client"] = ApiClient(cfg.api_url, cfg.timeout_seconds)
        st.session_state["phoenix_url"] = cfg.phoenix_url
    return st.session_state["api_client"]


def state(key: str, default: Any) -> Any:
    """``st.session_state[key]``, set to ``default`` the first time."""
    if key not in st.session_state:
        st.session_state[key] = default
    return st.session_state[key]


def show_error(exc: ApiError) -> None:
    """An API refusal, in words the user can act on."""
    if exc.status == 401:
        st.session_state.pop("token", None)
        st.warning("Your demo session ended. Sign in again.")
    elif exc.status == 429:
        st.warning("Too many messages in a minute. Wait a moment, then try again.")
    else:
        st.error(exc.message)


def sidebar(api: Any) -> None:
    """The profile picker, sign in and out, and the API's health."""
    with st.sidebar:
        st.header("VoltCart support (demo)")
        st.info(DEMO_NOTE)
        token = st.session_state.get("token")
        if token is None:
            try:
                profiles = api.profiles()
            except ApiError as exc:
                st.error(exc.message)
                return
            labels = {p["label"]: p["user_id"] for p in profiles}
            choice = st.selectbox("Demo profile", list(labels), key="picker")
            if st.button("Sign in", type="primary", key="sign_in"):
                try:
                    session = api.sign_in(labels[choice])
                except ApiError as exc:
                    show_error(exc)
                    return
                st.session_state.update(
                    token=session["token"], profile=session["profile"], messages=[], draft=None
                )
                st.rerun()
        else:
            profile = st.session_state["profile"]
            st.success(f"Signed in as {profile['label']}")
            if st.button("Sign out", key="sign_out"):
                with contextlib.suppress(ApiError):  # an expired session is out already
                    api.sign_out(token)
                for key in ("token", "profile", "messages", "draft"):
                    st.session_state.pop(key, None)
                st.rerun()
        health = health_status(api)
        st.caption(f"API health: {health}")


def health_status(api: Any) -> str:
    """One line: "ok", or the checks that failed."""
    try:
        report = api.health()
    except ApiError as exc:
        return exc.message
    failed = [f"{k}: {v}" for k, v in report.get("checks", {}).items() if v != "ok"]
    return "ok" if not failed else "; ".join(failed)


def badges(meta: dict) -> None:
    """Route, cache and time badges, sources, and the trace link, under a reply."""
    row = st.container(horizontal=True)
    with row:
        route = meta.get("route")
        if route:
            st.badge(f"route: {ROUTE_LABELS.get(route, route)}", color="blue")
        cache = meta.get("cache")
        if cache:
            hit = meta.get("cache_hit")
            st.badge("cache: hit" if hit else f"cache: {cache}", color="green" if hit else "gray")
        total = (meta.get("timings_ms") or {}).get("total")
        if total is not None:
            st.badge(f"{total / 1000:.1f} s", color="orange")
    sources = meta.get("sources") or []
    if sources:
        with st.expander(f"Sources ({len(sources)})"):
            for s in sources:
                section = f" > {s['section']}" if s.get("section") else ""
                trust = "" if s.get("trust") == "store" else f" ({s.get('trust')})"
                st.markdown(f"[{s['number']}] **{s['title']}**{section}{trust}")
    trace_id = meta.get("trace_id")
    if trace_id:
        base = st.session_state.get("phoenix_url", "http://localhost:6006")
        st.markdown(f"[Open this answer's trace in Phoenix]({base}/redirects/traces/{trace_id})")


def draft_card(api: Any, token: str) -> None:
    """The waiting draft, with Approve and Reject."""
    draft = st.session_state.get("draft")
    if not draft:
        return
    with st.container(border=True):
        st.subheader("Ticket draft waiting for your approval")
        st.markdown(
            f"**Kind:** {draft['kind']}  \n"
            f"**Order:** {draft.get('order_id') or 'no order'}  \n"
            f"**Customer:** {draft['customer_id']}  \n"
            f"**Reason:** {draft['reason']}"
        )
        st.caption(f"Draft {draft['draft_id']} · hash {draft['hash'][:12]}…")
        st.caption("Nothing is submitted until you press Approve.")
        approve_col, reject_col = st.columns(2)
        decided = None
        try:
            if approve_col.button("Approve", type="primary", key="approve"):
                decided = api.approve(token, draft["draft_id"], draft["hash"])
            if reject_col.button("Reject", key="reject"):
                decided = api.reject(token, draft["draft_id"])
        except ApiError as exc:
            show_error(exc)
            return
        if decided is not None:
            st.session_state["messages"].append(
                {"role": "assistant", "text": decided["text"], "meta": {}}
            )
            st.session_state["draft"] = None
            st.rerun()


def chat(api: Any, token: str) -> None:
    """The conversation, the draft card and the message box."""
    for message in state("messages", []):
        with st.chat_message(message["role"]):
            st.markdown(message["text"])
            if message["role"] == "assistant" and message.get("meta"):
                badges(message["meta"])
    draft_card(api, token)
    text = st.chat_input("Ask about returns, warranties, products or your orders")
    if text:
        st.session_state["messages"].append({"role": "user", "text": text, "meta": {}})
        try:
            with st.spinner("Thinking…"):
                reply = api.chat(token, text)
        except ApiError as exc:
            show_error(exc)
            return
        st.session_state["messages"].append(
            {"role": "assistant", "text": reply["answer"], "meta": reply}
        )
        st.session_state["draft"] = reply.get("pending_draft")
        st.rerun()


def main() -> None:
    """Draw the page."""
    st.set_page_config(page_title="VoltCart support (demo)", page_icon="⚡", layout="wide")
    api = client()
    sidebar(api)
    token = st.session_state.get("token")
    st.title("VoltCart support assistant")
    if token is None:
        st.markdown(
            "Sign in with a demo profile in the sidebar, then ask a question, for example "
            "*Can I return opened headphones?* or *Is my TV still under warranty?*"
        )
        return
    chat(api, token)


main()
