"""What a cached answer may be reused for (Session 15): the scope and the exact tokens.

Two questions may share an answer only if **everything that changes the answer** matches
exactly, and only then does their meaning get compared (``cache/semantic.py``):

- the **scope**: stage, region, role (which decides the collections), the reference
  date, and the **knowledge-base version**, a digest of every chunk's ``source_hashes``
  in the collections that role reads. Any re-ingest, full or ``--changed``, changes it,
  so old answers stop matching;
- the **product codes** the rewriter extracted (XR-2200 never answers XR-2000);
- the **literal tokens**: every number and code-like token left in the rewritten
  question once catalogue product names and codes are removed (E-74 vs E-47, 30 vs 15
  days, 2027). Embeddings rate such pairs as near-identical, so they are compared
  exactly instead.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass

from rag_assistant.schemas import Product

LITERAL = re.compile(r"\b[A-Za-z]{0,4}-?\d+(?:[.,]\d+)?[A-Za-z]{0,3}\b")


@dataclass(frozen=True)
class CacheScope:
    """Everything that must match exactly for a cached answer to be reused."""

    stage: str
    region: str
    role: str
    reference_date: str
    kb_version: str

    def key(self) -> str:
        """A stable string for the store."""
        return json.dumps(asdict(self), sort_keys=True)


def normalise_code(code: str) -> str:
    """``XR-2200``, ``xr2200`` and ``XR 2200`` all become ``XR2200``."""
    return re.sub(r"[\s-]", "", code).upper()


def product_codes(codes: Iterable[str]) -> tuple[str, ...]:
    """The rewriter's product codes, normalised and sorted (order doesn't matter)."""
    return tuple(sorted({normalise_code(c) for c in codes}))


def name_forms(name: str) -> list[str]:
    """A product name and its shorter forms of two or more words ("NoteBook 14 Laptop"
    is also "NoteBook 14"), longest first."""
    words = name.split()
    return [" ".join(words[:n]) for n in range(len(words), 1, -1)] or [name]


def _without_products(text: str, catalogue: Sequence[Product]) -> str:
    """``text`` with every catalogue product name and code removed (they are compared
    as product codes instead, so "PB-20K" and "PowerBank 20K" don't count as numbers)."""
    out = text
    names = sorted({n for p in catalogue for n in name_forms(p.name)}, key=len, reverse=True)
    for name in names:
        out = re.sub(re.escape(name), " ", out, flags=re.IGNORECASE)
    for product in catalogue:
        compact = re.escape(normalise_code(product.code))
        spaced = r"[\s-]?".join(re.escape(part) for part in re.split(r"[\s-]", product.code))
        out = re.sub(rf"\b({spaced}|{compact})\b", " ", out, flags=re.IGNORECASE)
    return out


def literal_tokens(text: str, catalogue: Sequence[Product] = ()) -> tuple[str, ...]:
    """Numbers and code-like tokens in ``text`` (catalogue products aside), normalised."""
    rest = _without_products(text, catalogue)
    return tuple(sorted({normalise_code(t) for t in LITERAL.findall(rest)}))


def kb_version(source_hashes: Iterable[str]) -> str:
    """A short digest of every ``doc_id=hash`` stored in a role's collections."""
    digest = hashlib.sha256()
    for entry in sorted(set(source_hashes)):
        digest.update(entry.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()[:16]


def collection_hashes(collections: Sequence[object]) -> list[str]:
    """Every ``source_hashes`` entry in ``collections`` (Weaviate collections)."""
    found: list[str] = []
    for collection in collections:
        for obj in collection.iterator(return_properties=["source_hashes"]):  # type: ignore[attr-defined]
            found += list(obj.properties.get("source_hashes") or ())
    return found
