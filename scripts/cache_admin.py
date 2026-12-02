"""Look at or clear the semantic cache (Session 15).

Usage:
    python scripts/cache_admin.py --stats   # answers stored, per scope
    python scripts/cache_admin.py --clear   # delete every stored answer

The cache lives in ``cache.semantic_path`` (``.cache/semantic_cache.sqlite``, git-ignored).
It also invalidates itself: a re-ingest changes the knowledge-base version in every key.
"""

from __future__ import annotations

import argparse
import json
import sys

from rag_assistant.cache.store import CacheStore
from rag_assistant.config import get_settings


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--stats", action="store_true", help="answers stored, per scope")
    group.add_argument("--clear", action="store_true", help="delete every stored answer")
    return parser.parse_args()


def main() -> int:
    """Print the stats or clear the store."""
    args = parse_args()
    store = CacheStore(get_settings().cache.resolved_semantic_path)
    try:
        if args.clear:
            print(f"Cleared {store.clear()} cached answers from {store.path}")
            return 0
        print(f"{store.count()} cached answers in {store.path}")
        for scope, count in store.scopes():
            fields = json.loads(scope)
            print(
                f"  {count:4d}  {fields['stage']} {fields['region']} {fields['role']} "
                f"{fields['reference_date']} kb {fields['kb_version']}"
            )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
