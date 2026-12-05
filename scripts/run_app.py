"""Start the API and the UI together: ``python scripts/run_app.py``.

- API: ``python -m rag_assistant.api`` on http://127.0.0.1:8000 (the v12 assistant).
- UI: Streamlit on http://127.0.0.1:8501, which talks only to the API.

Both listen on this machine only (the ``api:`` and ``ui:`` blocks of configs/base.yaml).
The UI starts once the API's health check answers; Ctrl+C stops both. Streamlit's usage
statistics are switched off. Run ``python scripts/bootstrap.py`` once before the first start.
Add ``TRACING=1`` (and ``docker compose --profile tracing up -d``) for Phoenix trace links.
"""

from __future__ import annotations

import subprocess
import sys
import time

import httpx
import yaml

from rag_assistant.config import DEFAULT_CONFIG_PATH, PROJECT_ROOT, ApiSettings, UiSettings

STARTUP_TIMEOUT_S = 300  # the first start loads the embedding and reranking models


def load_blocks() -> tuple[ApiSettings, UiSettings]:
    """The ``api:`` and ``ui:`` config blocks (no keys are read here)."""
    data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return ApiSettings.model_validate(data.get("api") or {}), UiSettings.model_validate(
        data.get("ui") or {}
    )


def wait_for_api(url: str, api: subprocess.Popen) -> None:
    """Wait until ``GET /health`` answers (ok or degraded), or the API process exits."""
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if api.poll() is not None:
            raise SystemExit(f"The API stopped during start-up (exit {api.returncode}).")
        try:
            response = httpx.get(f"{url}/health", timeout=60)
            checks = response.json().get("checks", {})
            failed = {k: v for k, v in checks.items() if v != "ok"}
            print(f"API health: {failed or 'ok'}", flush=True)
            return
        except (httpx.HTTPError, ValueError):
            time.sleep(2)
    raise SystemExit("The API didn't answer within the start-up timeout.")


def main() -> int:
    """Start both, wait, and stop both on Ctrl+C or when either exits."""
    api_cfg, ui_cfg = load_blocks()
    api_url = f"http://{api_cfg.host}:{api_cfg.port}"
    print(f"Starting the API on {api_url} ...", flush=True)
    api = subprocess.Popen([sys.executable, "-m", "rag_assistant.api"], cwd=PROJECT_ROOT)
    ui = None
    try:
        wait_for_api(api_url, api)
        ui_url = f"http://{ui_cfg.host}:{ui_cfg.port}"
        print(f"Starting the UI on {ui_url} ...", flush=True)
        ui = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(PROJECT_ROOT / "src" / "rag_assistant" / "ui" / "app.py"),
                "--server.address",
                ui_cfg.host,
                "--server.port",
                str(ui_cfg.port),
                "--server.headless",
                "true",
                "--browser.gatherUsageStats",
                "false",
                "--client.toolbarMode",
                "minimal",
            ],
            cwd=PROJECT_ROOT,
        )
        print(f"\nOpen {ui_url} in your browser. Ctrl+C stops both.\n", flush=True)
        while api.poll() is None and ui.poll() is None:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...", flush=True)
    finally:
        for process in (ui, api):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
