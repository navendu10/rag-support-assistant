"""Router accuracy on the labelled routes (Session 15): rules alone, then with the model.

Usage:
    python scripts/route_eval.py            # rules, plus the small model for unsure items
    python scripts/route_eval.py --no-llm   # rules only (unsure stays unsure)

Reads data/golden/routes.jsonl (50 golden questions and 25 agent scenarios, each with its
correct route) and writes results/v12/routing.md: accuracy, a confusion table and every
miss. The rules make no model call; only messages they are unsure about reach the small
model (through the LLM cache).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from rag_assistant.config import get_settings, load_prompts
from rag_assistant.llm import make_chat_model, usage_since, usage_snapshot
from rag_assistant.routing.router import Router, route_completer
from rag_assistant.routing.rules import ROUTES, route_by_rules
from rag_assistant.schemas import Turn, load_catalogue

ROUTES_FILE = Path("data/golden/routes.jsonl")
SCENARIOS = Path("data/golden/agent_scenarios.jsonl")
OUT = Path("results/v12/routing.md")


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-llm", action="store_true", help="rules only")
    return parser.parse_args()


def load_items(settings: object) -> list[dict]:
    """Every labelled message: id, source, question, history, user, correct route."""
    paths = settings.paths  # type: ignore[attr-defined]
    labels = {
        r["id"]: r
        for r in (json.loads(x) for x in paths.resolve(ROUTES_FILE).read_text("utf-8").splitlines())
    }
    raw = [
        *(json.loads(x) for x in paths.resolve(paths.golden_file).read_text("utf-8").splitlines()),
        *(json.loads(x) for x in paths.resolve(SCENARIOS).read_text("utf-8").splitlines()),
    ]
    return [{**item, "label": labels[item["id"]]["route"]} for item in raw]


def table(confusion: Counter, columns: list[str]) -> list[str]:
    """A confusion table: correct route down, routed to across."""
    lines = ["| correct \\ routed | " + " | ".join(columns) + " |",
             "|---|" + "---|" * len(columns)]  # fmt: skip
    for row in ROUTES:
        lines.append(f"| {row} | " + " | ".join(str(confusion[(row, c)]) for c in columns) + " |")
    return lines


def main() -> int:
    """Route every labelled message, write results/v12/routing.md, print the summary."""
    args = parse_args()
    settings = get_settings()
    catalogue = load_catalogue(
        settings.paths.resolve(settings.paths.generated_dir) / "manifest.json"
    )
    router = Router(
        catalogue,
        load_prompts()["route_question"],
        None
        if args.no_llm
        else route_completer(make_chat_model(settings, settings.llm.small_model)),
    )
    items = load_items(settings)
    before = usage_snapshot()
    rules_conf: Counter = Counter()
    final_conf: Counter = Counter()
    rows = []
    for item in items:
        history = [Turn(**t) for t in item.get("history", [])]
        rules = route_by_rules(item["question"], history, catalogue)
        rules_conf[(item["label"], rules.route or "unsure")] += 1
        decision = router.route(item["question"], history)
        routed = (rules.route or "unsure") if args.no_llm else decision.route
        final_conf[(item["label"], routed)] += 1
        rows.append((item, rules, decision, routed))
    usage = usage_since(before)
    n = len(items)
    rules_right = sum(v for (a, b), v in rules_conf.items() if a == b)
    final_right = sum(v for (a, b), v in final_conf.items() if a == b)
    unsure = sum(v for (_, b), v in rules_conf.items() if b == "unsure")
    lines = [
        "# Router accuracy (v12)",
        "",
        f"{n} labelled messages (data/golden/routes.jsonl): 50 golden questions and 25 agent "
        "scenarios. Written by `python scripts/route_eval.py`"
        + (" --no-llm" if args.no_llm else "")
        + ".",
        "",
        f"- **Rules alone:** {rules_right}/{n} routed correctly, {unsure} unsure, "
        f"{n - rules_right - unsure} wrong.",
        f"- **Rules, then the small model for unsure messages:** {final_right}/{n} correct.",
        f"- Model calls: {sum(u['requests'] for u in usage.values())} (uncached HTTP requests).",
        "- The rules were written while reading these same messages, so these numbers are "
        "optimistic (see docs/routing-and-cache.md).",
        "",
        "## Rules alone",
        "",
        *table(rules_conf, [*ROUTES, "unsure"]),
        "",
        "## Rules, then the model",
        "",
        *table(final_conf, [*ROUTES, *(["unsure"] if args.no_llm else [])]),
        "",
        "## Every message the rules didn't route correctly",
        "",
        "| id | correct | rules | final | decided by | reason |",
        "|---|---|---|---|---|---|",
    ]
    for item, rules, decision, routed in rows:
        if rules.route != item["label"]:
            reason = decision.reason.replace("|", "\\|")
            lines.append(
                f"| {item['id']} | {item['label']} | {rules.route or 'unsure'} | {routed} | "
                f"{decision.decided_by} | {reason} |"
            )
    out = settings.paths.resolve(OUT)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
