"""Routing (Session 15): the rules, the model fallback, and the access rule. No network."""

from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from datetime import date

import pytest

from rag_assistant.agent.graph import AgentResult
from rag_assistant.config import load_stage
from rag_assistant.pipeline import Answer
from rag_assistant.routing.pipeline import RoutedPipeline
from rag_assistant.routing.router import FALLBACK_ROUTE, RouteDecision, Router
from rag_assistant.routing.rules import route_by_rules
from rag_assistant.schemas import Product, Turn, User

UK = User(user_id="cust_uk_01", name="Oliver Bennett", role="customer", region="UK")
STAFF = User(user_id="agent_01", name="Support Agent 01", role="agent", region="ALL")
CATALOGUE = [Product(code="XR-2200", name="XR-2200 Wi-Fi Router", category="Networking")]
PROMPT = "history: {history}\nmessage: {message}"


@pytest.mark.parametrize(
    ("message", "route"),
    [
        ("How do I factory reset the XR-2200?", "knowledge"),
        ("Can I return opened headphones?", "knowledge"),
        ("What's the status of order VC-20001?", "agent"),
        ("Hi, which orders do I have?", "agent"),
        ("Please draft a return ticket for my opened AeroBuds Pro, order VC-10002.", "agent"),
        ("Is my XR-2200 router still under warranty?", "agent"),
        ("I opened my NoteBook 14 last week. Can I still send it back?", "knowledge"),
        (
            "My TV has lines on the screen. I bought it in March. Is it still covered, and "
            "can you sort out a repair?",
            "agent_search_first",
        ),
        (
            "Is there a student discount? If you can't find one, please draft a handoff ticket.",
            "agent_search_first",
        ),
    ],
)
def test_rules(message: str, route: str) -> None:
    """Order ids, order lists, actions and dateless 'still' go to the agent; the rest to
    the pipeline; an action plus a documents question searches first."""
    assert route_by_rules(message, (), CATALOGUE).route == route


def test_a_stated_time_in_the_history_keeps_it_on_the_knowledge_route() -> None:
    """'Can I still return it?' needs order data unless the customer said when."""
    message = "I've opened it. Can I still return it?"
    assert route_by_rules(message).route == "agent"
    earlier = [Turn(role="user", content="I bought the NoteBook 14 last week.")]
    assert route_by_rules(message, earlier).route == "knowledge"


def test_my_order_without_an_id_is_unsure() -> None:
    """The rules don't guess: the small model decides."""
    decision = route_by_rules("My order arrived a week late. Can I get a credit?")
    assert decision.route is None and not decision.sure


def test_the_model_decides_only_when_the_rules_are_unsure() -> None:
    """A sure rule never calls the model; an unsure one does, once."""
    calls: list[str] = []

    def complete(prompt: str) -> str:
        calls.append(prompt)
        return json.dumps({"route": "knowledge", "reason": "a policy question"})

    router = Router(CATALOGUE, PROMPT, complete)
    assert router.route("How do I factory reset the XR-2200?").decided_by == "rules"
    assert calls == []
    decision = router.route("How do I track my order?")
    assert (decision.route, decision.decided_by) == ("knowledge", "model")
    assert len(calls) == 1 and "How do I track my order?" in calls[0]


@pytest.mark.parametrize(
    "reply",
    ["not json", json.dumps({"route": "admin", "reason": "x"}), json.dumps({"route": "agent"})],
)
def test_an_unusable_model_reply_goes_to_the_agent(reply: str) -> None:
    """Invalid JSON, an unknown route or a missing reason: the safe default."""
    router = Router(CATALOGUE, PROMPT, lambda _: reply)
    decision = router.route("Where is my order?")
    assert (decision.route, decision.decided_by) == (FALLBACK_ROUTE, "fallback")


def test_without_a_model_unsure_goes_to_the_agent() -> None:
    """No completer: the fallback, never a guess."""
    assert Router(CATALOGUE).route("Where is my order?").route == FALLBACK_ROUTE


def test_the_router_never_sees_the_user() -> None:
    """Routes can't change access: neither the rules nor the router take a user."""
    assert "user" not in inspect.signature(Router.route).parameters
    assert "user" not in inspect.signature(route_by_rules).parameters


# ------------------------------------------------------------------ the access rule


@dataclass
class FakeKnowledge:
    """The v11 pipeline's surface the router uses; records who it searched for."""

    users: list = field(default_factory=list)

    def answer(self, question, user, history=(), retrieve_k=None, as_of=None) -> Answer:  # noqa: ANN001
        self.users.append(user)
        return Answer(text="15 days.", context=[], retrieved=[], model_text="15 days.")

    def regions_for(self, user):  # noqa: ANN001, ANN201
        return (user.region, "ALL")

    def close(self) -> None:
        """Nothing to close."""


@dataclass
class FakeAgent:
    """The agent's surface the router uses; records who it ran for, and how."""

    calls: list = field(default_factory=list)

    def answer(
        self, question, user, history=(), retrieve_k=None, thread_id=None, first_search=False
    ):  # noqa: ANN001, ANN201, E501
        self.calls.append((user, first_search))
        trace = AgentResult("ok", [], [], 0, 1, 1, False, [], "answered", 1.0)
        return Answer(text="ok", context=[], retrieved=[], agent=trace)

    def pending(self, thread_id, user):  # noqa: ANN001, ANN201
        return None

    def close(self) -> None:
        """Nothing to close."""


class FixedRouter:
    """A router that always picks one route."""

    def __init__(self, route: str) -> None:
        """Always ``route``."""
        self._route = route

    def route(self, message: str, history: object = ()) -> RouteDecision:
        """The fixed route."""
        return RouteDecision(self._route, "fixed", "rules")  # type: ignore[arg-type]


@pytest.mark.parametrize("route", ["knowledge", "agent", "agent_search_first"])
@pytest.mark.parametrize("user", [UK, STAFF], ids=["customer", "staff"])
def test_every_route_searches_as_the_signed_in_user(route: str, user: User) -> None:
    """The same profile object reaches the pipeline or the agent on every route, so the
    Weaviate key, collections and region filter can only come from it."""
    knowledge, agent = FakeKnowledge(), FakeAgent()
    routed = RoutedPipeline(
        load_stage("v12"),
        FixedRouter(route),
        knowledge,
        agent,
        date(2026, 11, 1),  # type: ignore[arg-type]
    )
    answer = routed.answer("question", user)
    seen = knowledge.users + [u for u, _ in agent.calls]
    assert seen == [user] and seen[0] is user
    assert answer.route == route
    if route != "knowledge":
        assert agent.calls == [(user, route == "agent_search_first")]


def test_a_knowledge_answer_has_one_knowledge_call_for_the_scorers() -> None:
    """The knowledge route is the knowledge tool's pipeline; its trace says so."""
    routed = RoutedPipeline(
        load_stage("v12"),
        FixedRouter("knowledge"),
        FakeKnowledge(),
        FakeAgent(),
        date(2026, 11, 1),  # type: ignore[arg-type]
    )
    answer = routed.answer("question", UK)
    assert answer.agent.tools_used == ["search_knowledge_base"]
    assert answer.cache == "off"
