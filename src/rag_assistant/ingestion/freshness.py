"""Freshness at ingestion (Session 14, stage v11): validity dates and deduplication.

**Validity.** ``annotate`` writes each chunk's ``valid_from`` and ``valid_until`` (from
``retrieval.freshness.validity_map``) and its document's content hash.

**Deduplication.** The Markdown and print versions of a policy are the same text, so
v7 stores many chunks twice, and twins can take two of the five top slots. ``dedupe``
stores identical chunks once. Two chunks merge only when **all** of these match:

- the text, ignoring whitespace differences (``normalise``): runs of whitespace count as
  one space, and spaces beside a table pipe don't count (the PDF parser writes ``|a|b|``
  where the Markdown has ``| a | b |``);
- region, audience (which decides the collection, and so the role that may read it),
  trust level, effective date and validity end.

So an internal and a public chunk never merge, nor does a stale chunk with its current
twin. The merged chunk keeps the **canonical** source's fields (the web version over a
``-print`` twin, then the lowest doc_id), and ``sources`` lists every document it came
from, canonical first. Citations show the canonical source; recall counts any source.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from rag_assistant.ingestion.chunker import Chunk
from rag_assistant.retrieval.freshness import Validity, rfc3339
from rag_assistant.schemas import DocMetadata

PRINT_SUFFIX = "-print"
_SPACES = re.compile(r"\s+")
_PIPE = re.compile(r" ?\| ?")


def normalise(text: str) -> str:
    """The text with every run of whitespace collapsed to one space, no space beside a
    table pipe, trimmed: two texts that differ only in whitespace normalise alike."""
    return _PIPE.sub("|", _SPACES.sub(" ", text)).strip()


def merge_key(chunk: Chunk, text: str) -> str:
    """SHA-256 of ``text`` and every field that must match for two chunks to merge."""
    parts = [
        text,
        chunk.region,
        chunk.audience,
        chunk.trust,
        chunk.effective_date or "",
        chunk.valid_until or "",
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def annotate(
    chunks: Sequence[Chunk], validity: Mapping[str, Validity], hashes: Mapping[str, str]
) -> list[Chunk]:
    """Each chunk with its validity dates, its document as its only source, its document's
    hash and its merge key (on the normalised text).

    Raises:
        KeyError: if a chunk's document has no validity or hash (not in the manifest).
    """
    annotated = []
    for chunk in chunks:
        window = validity[chunk.doc_id]
        dated = replace(
            chunk,
            valid_from=rfc3339(window.valid_from),
            valid_until=rfc3339(window.valid_until),
            sources=(chunk.doc_id,),
            source_hashes=(f"{chunk.doc_id}={hashes[chunk.doc_id]}",),
        )
        annotated.append(replace(dated, dedup_key=merge_key(dated, normalise(chunk.text))))
    return annotated


def canonical_order(doc_id: str) -> tuple[bool, str]:
    """Sort key: the web version before its ``-print`` twin, then by doc_id."""
    return (doc_id.endswith(PRINT_SUFFIX), doc_id)


def _merge(group: Sequence[Chunk]) -> Chunk:
    """One chunk for a group of identical chunks: the canonical one, with every source."""
    ordered = sorted(group, key=lambda c: (canonical_order(c.doc_id), c.chunk_index))
    sources = sorted({d for c in group for d in (c.sources or (c.doc_id,))}, key=canonical_order)
    hashes = sorted({h for c in group for h in (c.source_hashes or ())})
    by_doc = {h.split("=", 1)[0]: h for h in hashes}
    return replace(
        ordered[0],
        sources=tuple(sources),
        source_hashes=tuple(by_doc[d] for d in sources if d in by_doc),
    )


@dataclass(frozen=True)
class DedupStats:
    """What deduplication removed (``removed_exact`` counts byte-identical text only)."""

    chunks_in: int
    chunks_out: int
    removed_exact: int
    merged_groups: int

    @property
    def removed(self) -> int:
        """Chunks removed with whitespace-normalised matching (what is stored)."""
        return self.chunks_in - self.chunks_out


def _groups(chunks: Iterable[Chunk], key: str) -> dict[str, list[Chunk]]:
    """Chunks grouped by a key, first occurrence first ("normalised" or "exact")."""
    groups: dict[str, list[Chunk]] = {}
    for chunk in chunks:
        k = chunk.dedup_key if key == "normalised" else merge_key(chunk, chunk.text)
        groups.setdefault(str(k), []).append(chunk)
    return groups


def dedupe(chunks: Sequence[Chunk]) -> tuple[list[Chunk], DedupStats]:
    """Store identical chunks once (annotated chunks: they carry ``dedup_key``).

    Returns the kept chunks, in first-occurrence order, and the counts.

    Raises:
        ValueError: if a chunk has no ``dedup_key`` (run ``annotate`` first).
    """
    if any(c.dedup_key is None for c in chunks):
        raise ValueError("dedupe needs annotated chunks (dedup_key missing)")
    groups = _groups(chunks, "normalised")
    kept = [_merge(group) for group in groups.values()]
    exact = _groups(chunks, "exact")
    stats = DedupStats(
        chunks_in=len(chunks),
        chunks_out=len(kept),
        removed_exact=len(chunks) - len(exact),
        merged_groups=sum(1 for g in groups.values() if len(g) > 1),
    )
    return kept, stats


def hashes_of(docs: Iterable[DocMetadata]) -> dict[str, str]:
    """doc_id -> content hash, from the manifest.

    Raises:
        ValueError: if a document has no hash (data generated before Session 14).
    """
    found = {d.doc_id: d.content_hash for d in docs}
    missing = sorted(d for d, h in found.items() if h is None)
    if missing:
        raise ValueError(
            f"No content_hash for {missing[:3]}...: run python scripts/generate_data.py"
        )
    return {d: str(h) for d, h in found.items()}
