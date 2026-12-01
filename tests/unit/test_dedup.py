"""Deduplication at ingestion (Session 14, v11): identical chunks stored once.

Two chunks merge only when their whitespace-normalised text AND region, audience (the
collection, and so the role that may read it), trust level, effective date and validity
end all match. The merged chunk keeps the canonical source (web over print) and lists
every source.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from rag_assistant.config import Settings, load_stage
from rag_assistant.ingestion.chunker import Chunk
from rag_assistant.ingestion.freshness import annotate, dedupe, normalise
from rag_assistant.ingestion.pipeline import prepare_chunks
from rag_assistant.retrieval.freshness import Validity

TEXT = "[Returns > Windows]\n| Audio | Opened | 15 days |"
WINDOW = Validity(date(2026, 4, 1), date(2027, 1, 1))


def chunk(doc_id: str, text: str = TEXT, **fields: object) -> Chunk:
    """A UK public store chunk of a 2026 policy, with any field overridden."""
    base = Chunk(
        text=text,
        doc_id=doc_id,
        title="Returns",
        chunk_index=1,
        audience="public",
        region="UK",
        doc_type="policy",
        effective_date="2026-04-01",
    )
    return replace(base, **fields)  # type: ignore[arg-type]


def prepared(*chunks: Chunk) -> list[Chunk]:
    """Annotate ``chunks`` with one validity window and a hash per document."""
    ids = {c.doc_id for c in chunks}
    return annotate(chunks, dict.fromkeys(ids, WINDOW), {d: d[:1] * 64 for d in ids})


def test_print_twins_merge_into_the_web_version() -> None:
    """Identical web and print chunks: one chunk, canonical web id, both sources."""
    kept, stats = dedupe(prepared(chunk("returns-uk-2026-print"), chunk("returns-uk-2026")))
    assert len(kept) == 1
    merged = kept[0]
    assert merged.doc_id == "returns-uk-2026"
    assert merged.sources == ("returns-uk-2026", "returns-uk-2026-print")
    assert [h.split("=")[0] for h in merged.source_hashes or ()] == list(merged.sources)
    assert (stats.chunks_in, stats.chunks_out, stats.removed, stats.merged_groups) == (2, 1, 1, 1)


def test_an_internal_and_a_public_chunk_never_merge() -> None:
    """Same text, different audience: two chunks, so no role reads the other's chunk."""
    kept, stats = dedupe(
        prepared(chunk("policy-a"), chunk("pb-internal", audience="internal", doc_type="playbook"))
    )
    assert sorted(c.audience for c in kept) == ["internal", "public"]
    assert all(c.sources == (c.doc_id,) for c in kept)
    assert stats.removed == 0


@pytest.mark.parametrize(
    "difference",
    [
        {"region": "US"},
        {"trust": "third_party"},
        {"effective_date": "2025-01-01"},
    ],
)
def test_other_metadata_differences_never_merge(difference: dict) -> None:
    """Region, trust level and effective date must match too."""
    kept, _ = dedupe(prepared(chunk("doc-a"), chunk("doc-b", **difference)))
    assert len(kept) == 2


def test_a_different_validity_end_never_merges() -> None:
    """A chunk of a superseded version stays apart from an identical current one."""
    superseded = Validity(date(2026, 4, 1), date(2027, 1, 1))
    current = Validity(date(2026, 4, 1))  # no successor
    chunks = annotate(
        [chunk("doc-a"), chunk("doc-b")],
        {"doc-a": superseded, "doc-b": current},
        {"doc-a": "a" * 64, "doc-b": "b" * 64},
    )
    kept, _ = dedupe(chunks)
    assert len(kept) == 2


def test_whitespace_differences_merge_but_are_counted_apart() -> None:
    """The PDF parser's ``|a|b|`` matches ``| a | b |``: normalised, not exact."""
    pdf_text = "[Returns > Windows]\n|Audio|Opened|15 days|"
    assert normalise(pdf_text) == normalise(TEXT)
    kept, stats = dedupe(prepared(chunk("doc"), chunk("doc-print", text=pdf_text)))
    assert len(kept) == 1
    assert (stats.removed, stats.removed_exact) == (1, 0)


def test_different_words_never_merge() -> None:
    """Only whitespace is ignored."""
    kept, _ = dedupe(prepared(chunk("doc"), chunk("doc-print", text=TEXT.replace("15", "21"))))
    assert len(kept) == 2


def test_dedupe_needs_annotated_chunks() -> None:
    """Without validity and a merge key, nothing can be compared safely."""
    with pytest.raises(ValueError, match="annotated"):
        dedupe([chunk("doc")])


def test_v11_chunk_counts_on_the_generated_data(
    generated_dir: Path, offline_settings: Settings
) -> None:
    """The real knowledge base: 176 chunks in, 16 removed (13 byte-identical)."""
    settings = offline_settings
    paths = settings.paths.model_copy(update={"generated_dir": generated_dir})
    result = prepare_chunks(load_stage("v11"), settings.model_copy(update={"paths": paths}))
    stats = result.dedup
    assert stats is not None
    assert (stats.chunks_in, stats.chunks_out, stats.removed_exact) == (176, 160, 13)
    by_key = {c.dedup_key for c in result.chunks}
    assert len(by_key) == len(result.chunks)
    merged = [c for c in result.chunks if c.sources and len(c.sources) > 1]
    assert all(c.doc_id == c.sources[0] and not c.doc_id.endswith("-print") for c in merged)
    assert all(c.audience == "public" for c in merged)
