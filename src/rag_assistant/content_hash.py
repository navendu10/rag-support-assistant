"""Content hashes of generated documents (Session 14: incremental re-ingestion).

The generators write each document's hash into the manifest (``content_hash``), and
``scripts/ingest.py --changed`` compares it with the hash stored on the chunks.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def sidecar_path(pdf_path: Path) -> Path:
    """The ``.meta.json`` file that holds a PDF's metadata."""
    return pdf_path.with_suffix(".meta.json")


def file_hash(path: Path) -> str:
    """SHA-256 of a generated document.

    A PDF's metadata lives in its ``.meta.json`` sidecar, so the sidecar is hashed with
    it: a metadata-only change (a new ``superseded_by``) is still a change.
    """
    digest = hashlib.sha256(path.read_bytes())
    sidecar = sidecar_path(path)
    if path.suffix == ".pdf" and sidecar.is_file():
        digest.update(sidecar.read_bytes())
    return digest.hexdigest()
