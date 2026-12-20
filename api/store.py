"""Everything the API keeps, under one data folder:

    <data_dir>/documents/<document_id>/      Phase 1 output (manifest.json, images, original.pdf)
                                  extraction/ Phase 2 output (page cache, extracted_document.json)
    <data_dir>/ingestions/<ingestion_id>.json
    <data_dir>/extractions/<extraction_id>/  job.json, cases/<id>/case.json, spreadsheet.xlsx (+ .json report)
    <data_dir>/tmp/                           uploads being received

Identifiers are opaque (doc_<sha256 prefix>, ing_<random>, ext_<random>) so customer names
never appear in URLs or access logs. Every id is checked against its pattern before it is
turned into a path.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .errors import not_found

DOCUMENT_ID = re.compile(r"^doc_[0-9a-f]{20}$")
INGESTION_ID = re.compile(r"^ing_[0-9a-f]{24}$")
EXTRACTION_ID = re.compile(r"^ext_[0-9a-f]{24}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def document_id_for(file_hash: str) -> str:
    return "doc_" + file_hash[:20]


def read_json(path: Path) -> dict | None:
    for attempt in range(10):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except PermissionError:          # Windows: being replaced at this moment
            if attempt == 9:
                raise
            time.sleep(0.05)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # Windows: a reader has the file open for a moment
            if attempt == 9:
                raise
            time.sleep(0.05)


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.documents = self.root / "documents"
        self.ingestions = self.root / "ingestions"
        self.extractions = self.root / "extractions"
        self.tmp = self.root / "tmp"
        for d in (self.documents, self.ingestions, self.extractions, self.tmp):
            d.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    @contextmanager
    def lock(self, key: str):
        """One writer at a time per document / job (ingestion, extraction and deletion take it)."""
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            yield

    # ------------------------------------------------------------------ documents
    def document_dir(self, document_id: str) -> Path:
        if not DOCUMENT_ID.match(document_id or ""):
            raise not_found("document", document_id)
        return self.documents / document_id

    def manifest(self, document_id: str) -> dict:
        manifest = read_json(self.document_dir(document_id) / "manifest.json")
        if manifest is None:
            raise not_found("document", document_id)
        return manifest

    def extracted(self, document_id: str) -> dict | None:
        return read_json(self.document_dir(document_id) / "extraction" / "extracted_document.json")

    def document_settings(self, document_id: str) -> dict:
        """What a person told us about a document (e.g. its unit); kept apart from Phase 1 output."""
        return read_json(self.document_dir(document_id) / "settings.json") or {}

    def save_document_settings(self, document_id: str, settings: dict) -> None:
        write_json(self.document_dir(document_id) / "settings.json", settings)

    def document_ids(self) -> list[str]:
        return sorted(p.name for p in self.documents.iterdir()
                      if DOCUMENT_ID.match(p.name) and (p / "manifest.json").is_file())

    # ------------------------------------------------------------------ ingestions
    def save_ingestion(self, ingestion: dict) -> None:
        write_json(self.ingestions / f"{ingestion['ingestion_id']}.json", ingestion)

    def ingestion(self, ingestion_id: str) -> dict:
        data = read_json(self.ingestions / f"{ingestion_id}.json") if INGESTION_ID.match(ingestion_id or "") else None
        if data is None:
            raise not_found("ingestion", ingestion_id)
        return data

    # ------------------------------------------------------------------ extractions
    def extraction_dir(self, extraction_id: str) -> Path:
        if not EXTRACTION_ID.match(extraction_id or ""):
            raise not_found("extraction", extraction_id)
        return self.extractions / extraction_id

    def save_extraction(self, job: dict) -> None:
        write_json(self.extraction_dir(job["extraction_id"]) / "job.json", job)

    def extraction(self, extraction_id: str) -> dict:
        job = read_json(self.extraction_dir(extraction_id) / "job.json")
        if job is None:
            raise not_found("extraction", extraction_id)
        return job

    def extraction_jobs(self) -> list[dict]:
        jobs = []
        for p in self.extractions.iterdir():
            if EXTRACTION_ID.match(p.name) and (job := read_json(p / "job.json")):
                jobs.append(job)
        return sorted(jobs, key=lambda j: j["created_at"], reverse=True)
