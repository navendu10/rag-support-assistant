"""Routing rules (Session 15): which route a message takes, without a model call.

Three routes:

- ``knowledge``: the v11 pipeline directly (rewrite, search, rerank, grounded answer,
  guard). For policy, product and FAQ questions the documents answer.
- ``agent``: the tool-calling agent, for anything that needs the customer's own orders or
  an action (a ticket), and for order requests the agent must refuse.
- ``agent_search_first``: the agent, with ``search_knowledge_base`` run by our code
  before the model's first step, for a request that needs the documents **and** an order
  lookup or a draft.

The rules read only the message (and, for a stated time, the earlier turns). They never
see the user: routes don't change access (``routing/router.py``). When the signals are
missing or conflict, the result is **unsure** and the small model decides.

Signals:

- **order id** (``VC-12345``), **a list of orders** ("my orders", "show me all orders"),
  **"which of them"**: order data, so ``agent``.
- **an action** ("draft", "ticket", "sort out a repair", "cancel my order", "refund me"):
  ``agent``, or ``agent_search_first`` when the same message also asks a documents
  question and names no order.
- **"still" about the customer's own purchase** (still returnable, still covered) with no
  stated time anywhere in the conversation: the purchase date is needed, so ``agent``. With
  a stated time ("last week", "15 days ago", "on Monday") the policy answers it:
  ``knowledge``.
- **"my order" with no id** (and nothing above): unsure.
- otherwise ``knowledge``, naming any catalogue product the question mentions.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from rag_assistant.schemas import Product, Turn

Route = Literal["knowledge", "agent", "agent_search_first"]
ROUTES: tuple[Route, ...] = ("knowledge", "agent", "agent_search_first")

ORDER_ID = re.compile(r"\bVC-\d{5}\b", re.IGNORECASE)
ORDER_LIST = re.compile(
    r"\b(my orders|which orders|all (the )?orders|orders do i have|order history|"
    r"show me .{0,40}\borders)\b",
    re.IGNORECASE,
)
WHICH_OF = re.compile(r"\bwhich (one )?of (them|these|those|my)\b", re.IGNORECASE)
ACTION = re.compile(
    r"\b(draft|raise|open|create|file|submit)\b.{0,30}\b(ticket|claim|request)\b|"
    r"\b(handoff|hand-off) ticket\b|"
    r"\bsort (it |that |this )?out\b|\bsort out (a|the) (repair|return|refund)\b|"
    r"\barrange (a|the) (repair|return|collection|replacement)\b|"
    r"\b(cancel|refund) (my|the) (order|purchase)\b|\brefund me\b",
    re.IGNORECASE,
)
POSSESSION = re.compile(
    r"\bmy\b|\bI(?:'ve| have)? (bought|ordered|got|received|opened)\b", re.IGNORECASE
)
STILL_ELIGIBLE = re.compile(
    r"\bstill\b.{0,40}\b(return|send (it|them) back|covered|under warranty|within)\b",
    re.IGNORECASE,
)
MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
STATED_TIME = re.compile(
    rf"\b(\d+|a|one|two|three|four|five|six|seven|ten) (days?|weeks?|months?) ago\b|"
    rf"\blast ({MONTHS}|{DAYS}|week|month|year)\b|\b(on|in|since) ({MONTHS}|{DAYS})\b|"
    rf"\b(yesterday|today|this week|this month)\b",
    re.IGNORECASE,
)
MY_ORDER = re.compile(r"\bmy (order|delivery|parcel|purchase)\b", re.IGNORECASE)
DOCUMENTS_QUESTION = re.compile(
    r"\b(is (it|that|there|this)|are there|how (do|long|much|can)|what (is|does|are)|"
    r"can i|do you)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RuleDecision:
    """The rules' route (None: unsure), why, and the signals that fired."""

    route: Route | None
    reason: str
    signals: tuple[str, ...] = field(default_factory=tuple)

    @property
    def sure(self) -> bool:
        """Whether the rules decided."""
        return self.route is not None


def stated_time(message: str, history: Sequence[Turn]) -> bool:
    """Whether the customer said when they bought or received it, here or earlier."""
    earlier = " ".join(t.content for t in history if t.role == "user")
    return bool(STATED_TIME.search(message) or STATED_TIME.search(earlier))


def products_named(message: str, catalogue: Sequence[Product]) -> list[str]:
    """Catalogue product codes or names the message mentions (for the reason only)."""
    lowered = message.lower().replace("-", "")
    return [
        p.code
        for p in catalogue
        if p.code.lower().replace("-", "") in lowered or p.name.lower() in message.lower()
    ]


def signals_in(message: str, history: Sequence[Turn]) -> tuple[str, ...]:
    """Every signal that fires on ``message`` (see the module docstring)."""
    found = []
    checks = [
        ("order_id", ORDER_ID),
        ("order_list", ORDER_LIST),
        ("which_of", WHICH_OF),
        ("action", ACTION),
        ("my_order", MY_ORDER),
        ("documents_question", DOCUMENTS_QUESTION),
    ]
    found = [name for name, pattern in checks if pattern.search(message)]
    owns = bool(POSSESSION.search(message))
    if owns and STILL_ELIGIBLE.search(message):
        found.append("still_eligible")
    if stated_time(message, history):
        found.append("stated_time")
    return tuple(found)


def route_by_rules(
    message: str, history: Sequence[Turn] = (), catalogue: Sequence[Product] = ()
) -> RuleDecision:
    """The route the rules choose for ``message`` (``route`` None when unsure)."""
    s = signals_in(message, history)
    if "action" in s:
        if "order_id" not in s and "documents_question" in s:
            return RuleDecision(
                "agent_search_first", "an action plus a documents question, no order id", s
            )
        return RuleDecision("agent", "an action (a draft or ticket) on an order", s)
    if "order_id" in s:
        return RuleDecision("agent", "names an order id: needs that order's data", s)
    if "order_list" in s or "which_of" in s:
        return RuleDecision("agent", "asks about the customer's orders", s)
    if "still_eligible" in s and "stated_time" not in s:
        return RuleDecision(
            "agent", "'still' eligible for their own purchase, no date given: needs order data", s
        )
    if "my_order" in s:
        return RuleDecision(None, "'my order' without an order id: unclear", s)
    named = products_named(message, catalogue)
    reason = "a documents question" + (f" about {', '.join(named)}" if named else "")
    if "stated_time" in s:
        reason += "; the customer gave the time, so the policy answers it"
    return RuleDecision("knowledge", reason, s)
