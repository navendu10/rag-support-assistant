# ADR 0013: A FastAPI service with demo sessions, and a Streamlit UI that uses only the API

- **Status:** Accepted
- **Date:** 2026-12-02
- **Versions:** FastAPI 0.165.0, uvicorn 0.54.0, Streamlit 1.68.0, httpx 0.28.1.

## Context

v12 is the final assistant: a router in front of the knowledge pipeline and the agent,
with a semantic cache and human approval for ticket writes. Until now it was reachable
only through scripts (`ask.py`, `chat.py`) that take `--user` on the command line. A web
demo needs a service and a page. They raise four questions:

- How does the service know who is asking, without real accounts?
- How are drafts kept with the conversation that made them?
- How much of the stack should the web processes be able to touch?
- How do failures look to a client?

## Decision

1. **A FastAPI service in front of v12** (`api/`), on 127.0.0.1:8000. Endpoints:
   - `POST /session` and `DELETE /session`;
   - `POST /chat`;
   - `GET /drafts`, `POST /drafts/{id}/approve` and `POST /drafts/{id}/reject`;
   - `GET /health` and `GET /profiles`.

   It opens one v12 pipeline, with persistence, as `chat.py` does.
2. **Demo sign-in, held server-side.**
   - `POST /session` chooses a profile from `data/users.json` and returns a random bearer
     token. The server keeps the profile, thread id and history under the token's
     SHA-256, with an idle timeout and a session cap.
   - The sign-in is the only request that names a profile. Every other request model has
     `extra="forbid"` and no user field, so identity can come only from the session.
   - The UI and the API say plainly that this is "demo sign-in, not real authentication".
3. **Drafts are bound to the session that was shown them.** The API records each draft id
   (and hash) it returned to a session. A decision on any other id gets the same 404 as a
   made-up id, so ids can't be probed. v9's checks still run on approval: hash, owner,
   eligibility, duplicates and the daily limit.
4. **No admin key in any served process.**
   - The API, and the MCP servers it starts for role-keyed stages, load
     `load_role_settings()`, which discards `WEAVIATE_ADMIN_KEY` during validation.
   - The health check's index self-check uses the agent role's key, which may read both
     v11 collections.
   - The UI reads only the `ui:` block of `configs/base.yaml`, and holds no key at all.
5. **One error shape:** `{"error", "request_id"}`.
   - Validation errors list field names, never submitted values.
   - A crash returns "internal error"; the traceback goes to the server log with every
     key the process holds redacted, line by line.
6. **Small limits for a free-tier demo:**
   - a sliding-window rate limit per session (10 messages a minute);
   - a maximum message length;
   - one answer at a time behind a lock;
   - CORS only for the UI's origins.
7. **A Streamlit UI that talks only to the API** (`ui/`), through a small httpx client. It
   has:
   - the profile picker (staff labelled "Staff (demo)");
   - the chat, with route, cache and time badges;
   - cited sources;
   - a draft card with Approve and Reject;
   - a Phoenix link (`/redirects/traces/<id>`) when tracing is on.
8. **One command each:**
   - `scripts/bootstrap.py` sets up a fresh clone, is safe to re-run, never creates or
     overwrites `.env`, and never prints a key;
   - `scripts/run_app.py` starts the API and the UI together.

## Alternatives considered

- **Real authentication (OAuth or OIDC, passwords).** It is out of scope for a local
  portfolio demo, and would hide the point being shown: identity must come from the
  server, never from the request. The session layer is where an identity provider would
  plug in.
- **The user id in each request (`{"user_id": ..., "message": ...}`).** It is the classic
  insecure direct object reference. Any client could act as anyone. Refused by design and
  by test.
- **Signed client-side tokens (JWT) instead of server-side sessions.** No server state,
  but the history, thread id and shown drafts would still need a server-side store, and
  revocation (sign-out) gets harder. A token in a dict is simpler and enough here.
- **The UI calls the pipeline directly** (Streamlit importing `RoutedPipeline`). Simpler,
  but the UI process would hold model and database keys, and the API's checks (session
  identity, draft binding) would be bypassable. Going through the API keeps one door.
- **The admin key for the health check.** It is the easiest key that can read every
  collection, but a web-facing process would then hold the database root key. The agent
  role's key reads both collections and nothing more.
- **Approval by draft id alone.** The v9 hash is kept, so a draft changed after it was
  shown can't be approved.

## Consequences

- **Sessions live in memory.** A restart signs everyone out (drafts stay saved in the
  checkpoints, unapproved), and the API can't be scaled to several processes without a
  shared session store.
- **Anyone who can reach the API can pick any profile.** That's fine on 127.0.0.1 for a
  demo, and the reason the service binds there and both pages say so
  ([limits.md](../limits.md)).
- **Answers are serialised.** One answer at a time keeps the shared free-tier quota and
  the per-user MCP servers simple. It is a throughput limit, not a correctness one.
- **CORS is defence in depth.** Streamlit calls the API from its own server process, so
  the browser never calls the API directly; the origin list still blocks other pages
  from doing so.
