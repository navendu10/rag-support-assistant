"""First run in one command: Weaviate, the knowledge base, the index and the access keys.

Usage (after creating .env from .env.example and putting your Groq key in it):
    python scripts/bootstrap.py

It does, in order, skipping whatever is already done (safe to run again):

1. Check .env: it must exist and hold a real GROQ_API_KEY. It is never created or
   overwritten here; only missing Weaviate keys are added to it.
2. Create WEAVIATE_ADMIN_KEY in .env if it is missing or still the example's placeholder.
3. Start Weaviate (``docker compose up -d weaviate``) and wait until it is ready.
4. Generate the fictional knowledge base and order database (if not generated yet).
5. Ingest v11's collections, which the final stage v12 uses (if they don't exist yet).
6. Create the database roles and the customer and agent users; their keys go to .env.
7. Run ``scripts/check_setup.py`` (one small Groq call).

**No key is ever printed**, not even masked: the output of the steps that handle keys is
captured, and anything shown on failure has every .env value redacted.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import httpx

from rag_assistant.config import DEFAULT_ENV_PATH, PROJECT_ROOT, load_stage
from rag_assistant.security.access_setup import env_value, init_admin_key, is_placeholder

FINAL_STAGE = "v12"
READY_URL = "http://localhost:8080/v1/.well-known/ready"
READY_TIMEOUT_S = 180
STEPS = 7


def say(step: int, text: str) -> None:
    """One progress line."""
    print(f"[{step}/{STEPS}] {text}", flush=True)


def env_secrets() -> list[str]:
    """Every value in .env, to redact from anything shown."""
    if not DEFAULT_ENV_PATH.is_file():
        return []
    values = []
    for line in DEFAULT_ENV_PATH.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 8:
                values.append(value)
    return values


def redact(text: str) -> str:
    """``text`` with every .env value replaced."""
    for value in env_secrets():
        text = text.replace(value, "[redacted]")
    return text


def run(args: list[str], show: bool = False) -> None:
    """Run a command from the project root; on failure show its redacted output and stop."""
    result = subprocess.run(
        args, cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    output = redact((result.stdout or "") + (result.stderr or ""))
    if show:
        print(output.rstrip())
    if result.returncode != 0:
        if not show:
            print(output.rstrip())
        raise SystemExit(f"\nStopped: `{' '.join(args[1:3])}` failed (exit {result.returncode}).")


def python(script: str, *args: str) -> list[str]:
    """A command line running ``scripts/<script>`` with this interpreter."""
    return [sys.executable, str(PROJECT_ROOT / "scripts" / script), *args]


def check_env() -> None:
    """Step 1: .env exists and has a real Groq key (never created or overwritten here)."""
    if not DEFAULT_ENV_PATH.is_file():
        raise SystemExit(
            "No .env file. Create it from the example and add your Groq key:\n"
            "  Windows: Copy-Item .env.example .env\n"
            "  Linux:   cp .env.example .env\n"
            "then set GROQ_API_KEY=... in .env (https://console.groq.com/keys)."
        )
    text = DEFAULT_ENV_PATH.read_text(encoding="utf-8")
    if is_placeholder(env_value(text, "GROQ_API_KEY")) and not os.environ.get("GROQ_API_KEY"):
        raise SystemExit("GROQ_API_KEY in .env is missing or still the placeholder; add your key.")
    say(1, ".env found, with a Groq key")


def wait_for_weaviate() -> None:
    """Poll Weaviate's readiness endpoint (no key needed) until it answers."""
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            if httpx.get(READY_URL, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit(
        f"Weaviate wasn't ready after {READY_TIMEOUT_S}s: docker compose logs weaviate"
    )


def collections_exist(names: list[str]) -> bool:
    """Whether every collection in ``names`` exists (admin key: this is setup)."""
    from rag_assistant.config import load_settings
    from rag_assistant.ingestion.store import connect_admin

    with connect_admin(load_settings()) as client:
        return all(client.collections.exists(n) for n in names)


def main() -> int:
    """Run the steps in order."""
    check_env()
    _, created = init_admin_key(DEFAULT_ENV_PATH)
    say(2, f"WEAVIATE_ADMIN_KEY {'created in .env' if created else 'already set'}")
    run(["docker", "compose", "up", "-d", "weaviate"])
    wait_for_weaviate()
    say(3, "Weaviate is running and ready (http://localhost:8080)")
    if (PROJECT_ROOT / "data" / "generated" / "manifest.json").is_file():
        say(4, "knowledge base already generated")
    else:
        say(4, "generating the fictional knowledge base and orders...")
        run(python("generate_data.py"))
    owner = load_stage(load_stage(FINAL_STAGE).index_owner)
    names = sorted(owner.audience_collections.values())
    if collections_exist(names):
        say(5, f"index already built ({', '.join(names)})")
    else:
        say(5, f"ingesting {owner.name} (first run downloads the embedding models)...")
        run(python("ingest.py", "--stage", owner.name))
    run(python("setup_access.py"))
    say(6, "database roles and the customer and agent keys are set (keys stay in .env)")
    say(7, "checking the setup:")
    run(python("check_setup.py"), show=True)
    print("\nReady. Start the app with: python scripts/run_app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
