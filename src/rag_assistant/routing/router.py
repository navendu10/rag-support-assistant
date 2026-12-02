"""The router (Session 15): rules first, the small model only when the rules are unsure.

``Router.route(message, history)`` returns a ``RouteDecision``: the route, why, and who
decided (``rules``, ``model``, or ``fallback`` when the model's reply is unusable).

**Routes never change access.** The router sees only the conversation text and returns
only a route. It never receives the user, and it can't set a region, role, Weaviate key or
collection: every route builds its search from the signed-in user's profile, exactly as
before (``routing/pipeline.py``; tested in ``tests/unit/test_routing.py``). Picking the
"wrong" route can cost quality or a model call, never access.

**The model fallback.** For an unsure message the small model (``llm.small_model``)
answers with JSON ``{"route": ..., "reason": ...}``, validated by Pydantic. Anything else
(invalid JSON, an unknown route, an API error) routes to ``agent``: the agent can both
search and look up orders, so it is the safe default.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rag_assistant.routing.rules import Route, route_by_rules
from rag_assistant.schemas import Product, Turn
from rag_assistant.tracing.spans import span

Decider = Literal["rules", "model", "fallback"]
FALLBACK_ROUTE: Route = "agent"
Completer = Callable[[str], str]


class ModelRoute(BaseModel):
    """The small model's routing reply."""

    model_config = ConfigDict(extra="forbid")

    route: Literal["knowledge", "agent", "agent_search_first"]
    reason: str = Field(min_length=1, max_length=300)


@dataclass(frozen=True)
class RouteDecision:
    """Where a message goes, why, and who decided."""

    route: Route
    reason: str
    decided_by: Decider
    signals: tuple[str, ...] = ()


def _history_text(history: Sequence[Turn], turns: int = 4) -> str:
    """The last few turns as plain lines for the prompt."""
    lines = [f"{t.role}: {t.content}" for t in list(history)[-turns:]]
    return "\n".join(lines) if lines else "(none)"


class Router:
    """Rules first; the small model for unsure messages; ``agent`` if that fails."""

    def __init__(
        self,
        catalogue: Sequence[Product],
        prompt: str | None = None,
        complete: Completer | None = None,
    ) -> None:
        """``complete`` sends a prompt to the small model (None: unsure goes to the fallback)."""
        self._catalogue = list(catalogue)
        self._prompt = prompt
        self._complete = complete

    def route(self, message: str, history: Sequence[Turn] = ()) -> RouteDecision:
        """The route for ``message`` after ``history``."""
        with span("router", "CHAIN", **{"input.value": message}) as sp:
            decision = self._decide(message, history)
            sp.set_attribute("router.route", decision.route)
            sp.set_attribute("router.reason", decision.reason)
            sp.set_attribute("router.decided_by", decision.decided_by)
        return decision

    def _decide(self, message: str, history: Sequence[Turn]) -> RouteDecision:
        """Rules, then the model, then the fallback."""
        rules = route_by_rules(message, history, self._catalogue)
        if rules.route is not None:
            return RouteDecision(rules.route, rules.reason, "rules", rules.signals)
        if self._complete is None or self._prompt is None:
            return RouteDecision(
                FALLBACK_ROUTE, f"{rules.reason}; no model: agent", "fallback", rules.signals
            )
        prompt = self._prompt.format(history=_history_text(history), message=message)
        try:
            reply = ModelRoute.model_validate(json.loads(self._complete(prompt)))
        except (ValueError, ValidationError, RuntimeError) as exc:
            return RouteDecision(
                FALLBACK_ROUTE,
                f"{rules.reason}; model reply unusable ({type(exc).__name__}): agent",
                "fallback",
                rules.signals,
            )
        return RouteDecision(reply.route, reply.reason, "model", rules.signals)


def route_completer(model: object) -> Completer:
    """A ``Completer`` asking Groq for JSON matching ``ModelRoute`` (structured output)."""
    bound = model.bind(  # type: ignore[attr-defined]
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "route", "schema": ModelRoute.model_json_schema()},
        }
    )

    def complete(prompt: str) -> str:
        try:
            return str(bound.invoke(prompt).content)
        except Exception as exc:  # noqa: BLE001 - any API failure means "use the fallback"
            raise RuntimeError(str(exc)) from exc

    return complete
