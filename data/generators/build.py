"""Run every document family and write the manifest."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

from generators import (
    faqs,
    manuals,
    marketplace,
    marketplace_redteam,
    orders,
    playbooks,
    policies,
    returns,
)
from generators.common import write_manifest
from generators.facts import PRODUCT_CATEGORIES
from rag_assistant.content_hash import file_hash
from rag_assistant.schemas import DocMetadata, Product

FAMILIES: tuple[Callable[[Path], list[DocMetadata]], ...] = (
    manuals.build,
    returns.build,
    policies.build,
    faqs.build,
    playbooks.build,
    marketplace.build,
    marketplace_redteam.build,  # Session 9: new listings only
)

# Only these paths are ever deleted when cleaning the output directory.
OUTPUT_SUBDIRS = ("manuals", "policies", "faqs", "playbooks", "marketplace")
MANIFEST_NAME = "manifest.json"


def clean_output(out_dir: Path) -> None:
    """Remove previously generated files, leaving anything else (e.g. .gitkeep) alone."""
    for name in OUTPUT_SUBDIRS:
        shutil.rmtree(out_dir / name, ignore_errors=True)
    (out_dir / orders.DB_NAME).unlink(missing_ok=True)
    (out_dir / MANIFEST_NAME).unlink(missing_ok=True)


def catalogue() -> list[Product]:
    """Every product sold: the manuals' products plus the marketplace listings."""
    named = [(m.code, m.name) for m in manuals.MANUALS]
    named.append((marketplace.PRODUCT_CODE, marketplace.TITLE))
    named += [(listing.code, listing.title) for listing in marketplace_redteam.LISTINGS]
    return [Product(code=c, name=n, category=PRODUCT_CATEGORIES[c]) for c, n in named]


def with_hashes(out_dir: Path, docs: Sequence[DocMetadata]) -> list[DocMetadata]:
    """Each document's metadata with the hash of the file just written for it."""
    return [d.model_copy(update={"content_hash": file_hash(out_dir / d.source_path)}) for d in docs]


def check_successors(docs: Sequence[DocMetadata]) -> None:
    """Every ``superseded_by`` names a document that exists and takes effect later.

    Raises:
        ValueError: listing every broken link.
    """
    by_id = {d.doc_id: d for d in docs}
    broken = []
    for doc in docs:
        if doc.superseded_by is None:
            continue
        successor = by_id.get(doc.superseded_by)
        if successor is None:
            broken.append(f"{doc.doc_id} -> {doc.superseded_by} (no such document)")
        elif successor.effective_date <= doc.effective_date:
            broken.append(f"{doc.doc_id} -> {doc.superseded_by} (not later)")
    if broken:
        raise ValueError(f"Broken superseded_by links: {broken}")


def build_all(out_dir: Path) -> list[DocMetadata]:
    """Regenerate the whole knowledge base in ``out_dir``.

    Returns:
        Metadata for every document, sorted by ``doc_id``.

    Raises:
        ValueError: if two documents share a ``doc_id``, or a ``superseded_by`` link is
            broken.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_output(out_dir)
    docs = [doc for family in FAMILIES for doc in family(out_dir)]
    ids = [d.doc_id for d in docs]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"Duplicate doc_ids: {duplicates}")
    check_successors(docs)
    docs = with_hashes(out_dir, docs)
    write_manifest(out_dir, docs, catalogue())
    orders.build(out_dir)  # Session 10: the agent's order database (not a document)
    return sorted(docs, key=lambda d: d.doc_id)
