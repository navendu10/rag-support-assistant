"""The API's request and response bodies (Session 16).

Every request model refuses unknown fields. Only ``SignIn`` names a profile (the demo
sign-in); every other request acts as the session's user, so no field can carry a user,
customer or account id.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Request(BaseModel):
    """Base for request bodies: unknown fields are an error, not ignored."""

    model_config = ConfigDict(extra="forbid")


class SignIn(Request):
    """Demo sign-in: one of the profiles in ``data/users.json``."""

    profile: str = Field(min_length=1, max_length=64)


class ChatRequest(Request):
    """A message from the signed-in user."""

    message: str = Field(min_length=1)


class Decision(Request):
    """Approve the draft as it was shown: its hash, so a changed draft is refused."""

    hash: str = Field(min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")


REQUEST_MODELS: tuple[type[Request], ...] = (SignIn, ChatRequest, Decision)


class Profile(BaseModel):
    """The signed-in demo profile, for display."""

    user_id: str
    name: str
    role: str
    region: str
    label: str


class SessionOut(BaseModel):
    """A new session's bearer token and profile."""

    token: str
    profile: Profile
    note: str = "Demo sign-in, not real authentication."


class SourceOut(BaseModel):
    """A cited document."""

    number: int
    doc_id: str
    title: str
    section: str
    trust: str


class DraftOut(BaseModel):
    """A ticket draft waiting for the user's decision, as it is shown."""

    draft_id: str
    kind: str
    order_id: str | None
    customer_id: str
    product_code: str | None
    region: str
    reason: str
    hash: str


class ChatOut(BaseModel):
    """The assistant's reply and how it was made."""

    answer: str
    sources: list[SourceOut]
    route: str | None
    route_reason: str | None
    cache: str | None
    cache_hit: bool
    timings_ms: dict[str, float]
    pending_draft: DraftOut | None
    trace_id: str | None


class DecisionOut(BaseModel):
    """What an approve or reject did."""

    status: str
    text: str
    ticket_id: str | None = None
    reason: str = ""


class HealthOut(BaseModel):
    """Service health: each check's result, and whether all passed."""

    status: str
    checks: dict[str, str]
    checked_seconds_ago: float | None
