"""Choose the semantic cache's threshold on the cache cases (Session 15).

Usage:
    python scripts/cache_cases.py            # choose the threshold on cache_cases.jsonl
    python scripts/cache_cases.py --check data/golden/cache_cases_check.jsonl
                                             # an untouched set, at the configured threshold

For each pair in data/golden/cache_cases.jsonl (paraphrases that should hit, near-misses
that must miss), both messages are rewritten with v12's rewriter (the small model, through
the LLM cache), exactly as the knowledge route does before a lookup. Then, with no further
model call, it decides whether the second message would reuse the first one's answer:

- the **scope** must match: region and role (same stage, reference date and knowledge
  base here);
- the **product codes** must match;
- the **literal tokens** must match (reported with and without this rule);
- the rewritten questions' FastEmbed cosine similarity must reach the threshold.

It sweeps thresholds and writes results/v12/cache_cases.md: hits and wrong hits per
threshold, the chosen threshold (the lowest with no wrong hit, then the most hits), and
every pair's similarity.

**The rule** (Session 15, revised): the lowest threshold with no wrong hit that is also at
least ``MARGIN`` (0.02) above the similarity of every must-miss pair that passes the exact
checks, so one near-miss scoring a little higher than these ones can't become a hit.

``--check FILE`` runs a set that played no part in choosing (near-misses written after
the threshold was fixed) at the configured ``cache.semantic_threshold``, and writes
``results/v12/cache_cases_check.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from rag_assistant.cache.keys import literal_tokens, product_codes
from rag_assistant.cache.store import cosine
from rag_assistant.config import get_settings
from rag_assistant.embeddings import Embedder
from rag_assistant.llm import usage_since, usage_snapshot
from rag_assistant.pipeline import make_rewriter
from rag_assistant.schemas import load_catalogue, load_users

CASES = Path("data/golden/cache_cases.jsonl")
OUT = Path("results/v12/cache_cases.md")
CHECK_OUT = Path("results/v12/cache_cases_check.md")
THRESHOLDS = [round(0.80 + 0.01 * i, 2) for i in range(20)]
MARGIN = 0.02  # the threshold must clear every passing must-miss pair by this much


@dataclass(frozen=True)
class Side:
    """One message of a pair, after the rewrite."""

    question: str
    standalone: str
    scope: tuple[str, str]
    codes: tuple[str, ...]
    literals: tuple[str, ...]
    vector: list[float]


@dataclass(frozen=True)
class Pair:
    """A case and both sides."""

    id: str
    expect: str
    why: str
    first: Side
    second: Side

    @property
    def similarity(self) -> float:
        """Cosine similarity of the two rewritten questions."""
        return cosine(self.first.vector, self.second.vector)

    def blocked(self, literal_rule: bool) -> str | None:
        """Which exact part differs (None: only the similarity decides)."""
        if self.first.scope != self.second.scope:
            return "scope"
        if self.first.codes != self.second.codes:
            return "codes"
        if literal_rule and self.first.literals != self.second.literals:
            return "literals"
        return None

    def hits(self, threshold: float, literal_rule: bool) -> bool:
        """Whether the second message would reuse the first one's answer."""
        return self.blocked(literal_rule) is None and self.similarity >= threshold


def sweep(pairs: list[Pair], literal_rule: bool) -> list[tuple[float, int, int]]:
    """(threshold, hits on should-hit pairs, wrong hits on must-miss pairs)."""
    hits = [p for p in pairs if p.expect == "hit"]
    misses = [p for p in pairs if p.expect == "miss"]
    return [
        (
            t,
            sum(p.hits(t, literal_rule) for p in hits),
            sum(p.hits(t, literal_rule) for p in misses),
        )
        for t in THRESHOLDS
    ]


def closest_miss(pairs: list[Pair]) -> float:
    """The highest similarity among must-miss pairs that pass every exact check."""
    open_misses = [p.similarity for p in pairs if p.expect == "miss" and p.blocked(True) is None]
    return max(open_misses, default=0.0)


def choose(rows: list[tuple[float, int, int]], closest: float) -> float | None:
    """The lowest threshold with no wrong hit and at least ``MARGIN`` above ``closest``."""
    safe = [r[0] for r in rows if r[2] == 0 and r[0] >= closest + MARGIN - 1e-9]
    return min(safe, default=None)


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", type=Path, help="an untouched set, at the configured threshold")
    return parser.parse_args()


def main() -> int:
    """Rewrite every message, sweep thresholds (or check a set), write the report."""
    args = parse_args()
    settings = get_settings()
    manifest = settings.paths.resolve(settings.paths.generated_dir) / "manifest.json"
    catalogue = load_catalogue(manifest)
    users = {u.user_id: u for u in load_users(settings.paths.resolve(settings.paths.users_file))}
    rewriter = make_rewriter(settings)
    embedder = Embedder(settings.embedding)
    before = usage_snapshot()

    def side(user_id: str, question: str) -> Side:
        rewrite = rewriter.rewrite(question, ()).rewrite
        user = users[user_id]
        return Side(
            question,
            rewrite.standalone_question,
            (user.region, user.role),
            product_codes(rewrite.product_codes),
            literal_tokens(rewrite.standalone_question, catalogue),
            embedder.embed_one(rewrite.standalone_question),
        )

    source = args.check or CASES
    cases = [json.loads(x) for x in settings.paths.resolve(source).read_text("utf-8").splitlines()]
    pairs = [
        Pair(
            c["id"],
            c["expect"],
            c["why"],
            side(c["first"]["user_id"], c["first"]["question"]),
            side(c["second"]["user_id"], c["second"]["question"]),
        )  # fmt: skip
        for c in cases
    ]
    usage = usage_since(before)
    if args.check is not None:
        return write_check(settings, source, pairs, usage)
    with_rule, without_rule = sweep(pairs, True), sweep(pairs, False)
    closest = closest_miss(pairs)
    chosen = choose(with_rule, closest)
    n_hit = sum(p.expect == "hit" for p in pairs)
    n_miss = len(pairs) - n_hit
    lines = [
        "# Semantic cache: threshold on the cache cases",
        "",
        f"{len(pairs)} pairs (data/golden/cache_cases.jsonl): {n_hit} paraphrases that should "
        f"hit, {n_miss} near-misses that must miss. Both messages are rewritten as the "
        "knowledge route does, then compared offline. Written by `python scripts/cache_cases.py`.",
        "",
        f"- **Chosen threshold: {chosen}**: the lowest with no wrong hit and at least {MARGIN} "
        f"above the closest must-miss pair that passes the exact checks ({closest:.3f}).",
        f"- Rewrites: {sum(u['requests'] for u in usage.values())} uncached model calls.",
        "",
        "| Threshold | Hits (literal rule) | Wrong hits (literal rule) | Hits (no literal rule) "
        "| Wrong hits (no literal rule) |",
        "|---|---|---|---|---|",
    ]
    for (t, h, w), (_, h2, w2) in zip(with_rule, without_rule, strict=True):
        lines.append(f"| {t:.2f} | {h}/{n_hit} | {w}/{n_miss} | {h2}/{n_hit} | {w2}/{n_miss} |")
    lines += [
        "",
        "## Every pair",
        "",
        "| id | expect | why | similarity | blocked by | first (rewritten) | second (rewritten) |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in pairs:
        blocked = p.blocked(True) or "-"
        lines.append(
            f"| {p.id} | {p.expect} | {p.why} | {p.similarity:.3f} | {blocked} | "
            f"{p.first.standalone} | {p.second.standalone} |"
        )
    out = settings.paths.resolve(OUT)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[: 30 + len(THRESHOLDS)]))
    return 0


def write_check(settings: object, source: Path, pairs: list[Pair], usage: dict) -> int:
    """Report an untouched set at the configured threshold (and the next steps up)."""
    threshold = settings.cache.semantic_threshold  # type: ignore[attr-defined]
    misses = [p for p in pairs if p.expect == "miss"]
    lines = [
        "# Semantic cache: check on near-misses not used for tuning",
        "",
        f"{len(pairs)} pairs from `{source.as_posix()}`, written after the threshold was fixed "
        f"at {threshold}. Written by `python scripts/cache_cases.py --check`.",
        "",
        f"- Rewrites: {sum(u['requests'] for u in usage.values())} uncached model calls.",
    ]
    for t in sorted({threshold, 0.95, 0.96, 0.97}):
        wrong = [p.id for p in misses if p.hits(t, True)]
        lines.append(
            f"- At {t:.2f}: {len(wrong)}/{len(misses)} wrong hits"
            + (f" ({', '.join(wrong)})" if wrong else "")
            + (" (configured)" if t == threshold else "")
            + "."
        )
    lines += [
        "",
        "| id | why | similarity | blocked by | first (rewritten) | second (rewritten) |",
        "|---|---|---|---|---|---|",
    ]
    for p in pairs:
        lines.append(
            f"| {p.id} | {p.why} | {p.similarity:.3f} | {p.blocked(True) or '-'} | "
            f"{p.first.standalone} | {p.second.standalone} |"
        )
    out = settings.paths.resolve(CHECK_OUT)  # type: ignore[attr-defined]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
