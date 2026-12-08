"""Manifest construction and atomic writing."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy
import PIL
import pypdfium2 as pdfium

from . import __version__
from .config import PipelineConfig

MANIFEST_SCHEMA_VERSION = "1.0"


def tool_versions() -> dict[str, str]:
    return {
        "ingestion": __version__,
        "pypdfium2": pdfium.PYPDFIUM_INFO.version,
        "pdfium": str(pdfium.PDFIUM_INFO.build),
        "pillow": PIL.__version__,
        "numpy": numpy.__version__,
    }


def new_manifest(document_id: str, source_file: Path, config: PipelineConfig) -> dict:
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "document_id": document_id,
        "source_file": source_file.name,
        "file_hash": None,
        "hash_algorithm": "sha256",
        "file_size": None,
        "pdf_version": None,
        "total_pages": None,
        "status": "processing",
        "error": None,
        "warnings": [],
        "page_type_counts": {},
        "original_file": None,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool_versions": tool_versions(),
        "config": config.to_dict(),
        "pages": [],
    }


def write_manifest(manifest: dict, path: Path) -> None:
    """Write the manifest atomically so readers never see a half-written file."""
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
