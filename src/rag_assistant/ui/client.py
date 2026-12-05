"""The UI's only connection to the assistant: a small client for the API (Session 16).

The UI never imports the pipeline, opens Weaviate or reads a key; everything goes
through these HTTP calls. Its settings are the ``ui:`` block of configs/base.yaml only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import yaml

from rag_assistant.config import DEFAULT_CONFIG_PATH, UiSettings


def load_ui_settings(path: Path = DEFAULT_CONFIG_PATH) -> UiSettings:
    """The ``ui:`` block alone: the UI process needs no other setting and no key."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return UiSettings.model_validate(data.get("ui") or {})


class ApiError(Exception):
    """The API refused a request or couldn't be reached; ``message`` is safe to show."""

    def __init__(self, status: int, message: str) -> None:
        """``status`` 0 means the API couldn't be reached."""
        super().__init__(message)
        self.status = status
        self.message = message


class ApiClient:
    """Calls to the API, with the session token when signed in."""

    def __init__(self, base_url: str, timeout: float, transport: httpx.BaseTransport | None = None):
        """``transport`` lets tests answer without a network."""
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def _call(self, method: str, path: str, token: str | None = None, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError(0, f"the API isn't reachable ({type(exc).__name__})") from None
        if response.status_code == 204:
            return None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code >= 400 and response.status_code != 503:
            raise ApiError(response.status_code, str(body.get("error", "request refused")))
        return body

    def health(self) -> dict:
        """``GET /health`` (a 503 body is returned too: it lists the failed checks)."""
        return self._call("GET", "/health")

    def profiles(self) -> list[dict]:
        """The demo profiles for the picker."""
        return self._call("GET", "/profiles")

    def sign_in(self, profile: str) -> dict:
        """Demo sign-in; returns the token and profile."""
        return self._call("POST", "/session", json={"profile": profile})

    def sign_out(self, token: str) -> None:
        """End the session."""
        self._call("DELETE", "/session", token)

    def chat(self, token: str, message: str) -> dict:
        """Send a message; returns the answer and its badges."""
        return self._call("POST", "/chat", token, json={"message": message})

    def drafts(self, token: str) -> list[dict]:
        """The draft waiting for a decision (zero or one)."""
        return self._call("GET", "/drafts", token)

    def approve(self, token: str, draft_id: str, draft_hash: str) -> dict:
        """Approve the draft as shown."""
        return self._call("POST", f"/drafts/{draft_id}/approve", token, json={"hash": draft_hash})

    def reject(self, token: str, draft_id: str) -> dict:
        """Discard the draft."""
        return self._call("POST", f"/drafts/{draft_id}/reject", token)
