# Setup (Windows 11 and Linux)

The README's quick start is the short version of this page. Here are the prerequisites,
both shells, what each step does, how to check it, and what to do when something fails.

## 1. Prerequisites

| | Windows 11 | Linux (tested on Ubuntu 24.04) |
|---|---|---|
| Python 3.12 | python.org installer; check `py -3.12 --version` | `sudo apt install python3.12 python3.12-venv`; check `python3.12 --version` |
| Docker | Docker Desktop with the WSL 2 backend, running | Docker Engine with the Compose plugin (`docker compose version`); add yourself to the `docker` group |
| Git | git-scm.com | `sudo apt install git` |
| Disk and memory | about 3 GB free (Python packages, models, Docker images); Weaviate is capped at 1 GB RAM | same |
| A Groq API key | free at <https://console.groq.com/keys> | same |

The first run downloads the embedding and reranking models (about 200 MB) from Hugging
Face, so it needs internet access.

## 2. Clone and install

**Windows (PowerShell).** Windows PowerShell 5.1 chains commands with `;`, not `&&`.

```powershell
git clone https://github.com/navendu10/rag-support-assistant.git
cd rag-support-assistant
py -3.12 -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -e .
```

If activation is blocked, allow local scripts once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

**Linux (bash):**

```bash
git clone https://github.com/navendu10/rag-support-assistant.git
cd rag-support-assistant
python3.12 -m venv .venv && . .venv/bin/activate && pip install -e .
```

For development (tests, lint, hooks), also run
`pip install -r requirements-dev.txt; pre-commit install`.

## 3. The Groq key

```powershell
Copy-Item .env.example .env     # Linux: cp .env.example .env
notepad .env                    # Linux: nano .env
```

Replace `your-groq-api-key-here` with your key: `GROQ_API_KEY=gsk_...`. Leave the other
lines as they are; the next step fills them. `.env` is git-ignored; never commit it.

## 4. First run: `python scripts/bootstrap.py`

One command does the first-run setup, and it is safe to run again:

| Step | What it does | Skipped when |
|---|---|---|
| 1 | Checks `.env` exists and has a real `GROQ_API_KEY`. It never creates or overwrites `.env`. | never; it stops if the key is missing |
| 2 | Writes a random `WEAVIATE_ADMIN_KEY` to `.env`, replacing the example's placeholder | a real admin key is already there |
| 3 | `docker compose up -d weaviate`, then waits until Weaviate is ready | it is already running |
| 4 | Generates the fictional knowledge base and order database (`data/generated/`) | `manifest.json` exists |
| 5 | Ingests v11's collections, which the final stage v12 uses | both collections exist |
| 6 | Creates the database roles and the customer and agent users, and writes their keys to `.env` | never; it keeps keys that still work |
| 7 | Runs `scripts/check_setup.py` (one small Groq call) | never |

It prints step lines only, **never a key**, not even masked: the key-handling steps'
output is captured, and anything shown on failure has every `.env` value redacted. The
first run takes about 5 to 10 minutes, mostly model downloads and ingestion.

`check_setup.py` should then report every line as `[PASS]`:
- Python and the config;
- Weaviate (with the admin key);
- anonymous access refused;
- the customer key reads only the public collection;
- the agent key reads both;
- FastEmbed;
- Groq.

## 5. Run the app

```powershell
python scripts/run_app.py
```

It starts the API on http://127.0.0.1:8000 and, once its health check answers, the UI on
http://127.0.0.1:8501. Open the UI:
1. Pick a demo profile and sign in.
2. Ask, for example, "Can I return opened headphones?".
3. As Oliver Bennett (UK), try "I've opened the AeroBuds Pro from order VC-10002 and want
   to return them. Please draft a return ticket." to see a draft card with Approve and
   Reject.

Ctrl+C stops both. The first answer is slower: it loads the models and starts that user's
MCP server.

To call the API without the UI:

```bash
curl -s http://127.0.0.1:8000/health
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/session -H "Content-Type: application/json" \
  -d '{"profile":"cust_uk_01"}' | python -c "import sys,json;print(json.load(sys.stdin)['token'])")
curl -s -X POST http://127.0.0.1:8000/chat -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"message":"Can I return opened headphones?"}'
```

The other scripts (`ask.py`, `chat.py`, `evaluate.py` and more) are listed in
[CLAUDE.md](../CLAUDE.md#environment-windows-11-powershell-python-312-in-venv).

## 6. Optional: traces in Arize Phoenix

```powershell
docker compose --profile tracing up -d
$env:TRACING = "1"; python scripts/run_app.py     # Linux: TRACING=1 python scripts/run_app.py
```

Each answer in the UI then gets an "Open this answer's trace in Phoenix" link
(http://localhost:6006). Traces stay on this machine, and no span holds a key; see
[tracing.md](tracing.md).

## 7. Older stages and the full evaluation

The quick start builds only what v12 needs. To reproduce the stage-by-stage results:

```powershell
python scripts/ingest.py --stage v0        # v0-v4 (the insecure "before" stages, admin key)
python scripts/ingest.py --stage v5 ; python scripts/ingest.py --stage v7 ; python scripts/ingest.py --stage v7raw
python scripts/setup_access.py             # re-run after adding access-control stages
python scripts/evaluate.py --stage v7      # ~5-10 min uncached on the free tier
pytest                                     # unit tests (no network)
pytest -m "integration or security"        # need Weaviate; no model calls without --run-llm
```

## Configuration

Settings come from `configs/base.yaml`, overridden by `.env`, then by environment
variables. Nested keys use `__`, for example `LLM__SMALL_MODEL=openai/gpt-oss-20b` or
`API__PORT=8001`. The `api:` and `ui:` blocks hold the ports, the UI's origin (CORS),
the rate limit and the session timeout.

## Stopping and cleaning up

```powershell
docker compose down          # stop Weaviate (and Phoenix); data is kept
docker compose down -v       # also delete the stored collections and traces
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `bootstrap.py`: "No .env file" | Create it from `.env.example` (step 3) |
| `bootstrap.py`: "GROQ_API_KEY ... placeholder" | Put your real key in `.env` |
| Weaviate not ready / `ConnectError` | Start Docker Desktop (Windows) or the Docker service (Linux); `docker compose logs weaviate` |
| Weaviate refuses the admin key after you changed it | The key is read at container start: `docker compose up -d --force-recreate weaviate` |
| `check_setup.py`: role key FAIL | Re-run `python scripts/setup_access.py` |
| UI says "the API isn't reachable" | Start both with `run_app.py`; check `http://127.0.0.1:8000/health` |
| `/health` is 503 with `index: missing collections` | Run `python scripts/bootstrap.py` again (it ingests what's missing) |
| "Too many messages in a minute" | The per-session rate limit (`api.chat_rate`); wait, or raise it in `configs/base.yaml` |
| Groq `429` or slow answers | Free-tier limits; the client paces itself. Daily token limits reset after 24 hours |
| Groq `404 model_not_found` | Not every key can use every model; update `llm:` in `configs/base.yaml` |
| `docker compose up`: "ports are not available ... 127.0.0.1:50051" (Windows) | Windows has reserved the port (`netsh int ipv4 show excludedportrange protocol=tcp` lists 50000-50059). Add `WEAVIATE__GRPC_PORT=50151` (any free port) to `.env`; Docker Compose and the app both read it |
| Port 8000, 8501 or 8080 in use | Stop the other process, or change the port in `configs/base.yaml` (and `docker-compose.yml` for 8080) |
| `pip install` fails with `OSError: [Errno 2] No such file or directory` under `.venv\Lib\site-packages\streamlit\...` (Windows) | The path is longer than Windows' 260-character limit: Streamlit ships deeply nested files. Clone into a shorter folder (for example `C:\src\rag-support-assistant`) or enable long paths: https://pip.pypa.io/warnings/enable-long-paths |
| Hugging Face "symlinks" warning (Windows) | Harmless; enable Developer Mode to silence it |
