"""The work behind the endpoints: ingest uploads (Phase 1) and run extraction jobs
(Phase 2 for every document -> one case across documents -> the filled spreadsheet, Phase 3).

Nothing here logs figures, file contents or keys: log lines carry ids and counts only.
"""

from __future__ import annotations

import hashlib
import logging
import re
import copy
import shutil
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from fastapi import UploadFile

from extraction import ExtractionConfig, GeminiSettings, build_case, run_extraction
from extraction.gemini import GeminiCallError, GeminiConfigError
from extraction.periods import UNIT_CHOICES
from extraction.pipeline import Phase1OutputError
from ingestion import DocumentValidationError, PipelineConfig, process_document
from ingestion.manifest import write_manifest
from spreadsheet import fill_spreadsheet

from .errors import ApiError
from .settings import ApiSettings
from .store import Store, document_id_for, new_id, now, read_json

logger = logging.getLogger("api")
_CHUNK = 1024 * 1024
SPREADSHEET_FILE = "spreadsheet.xlsx"
QUEUED, RUNNING, SUCCEEDED, FAILED = "queued", "running", "succeeded", "failed"


# =========================================================================== ingestion (Phase 1)

def _safe_filename(name: str | None) -> str:
    stem = Path(name or "document.pdf").name
    stem = re.sub(r"[^\w.\- ]+", "_", stem).strip(" .") or "document.pdf"
    return stem if stem.lower().endswith(".pdf") else stem[:150] + ".pdf"


async def receive_upload(upload: UploadFile, folder: Path, max_bytes: int) -> dict:
    """Stream one upload to disk, enforcing the size limit and the PDF signature."""
    folder.mkdir(parents=True)
    path = folder / "upload.pdf"          # neutral on disk: Phase 1 logs the file name
    sha, size, head = hashlib.sha256(), 0, b""
    with path.open("wb") as fh:
        while chunk := await upload.read(_CHUNK):
            size += len(chunk)
            if size > max_bytes:
                raise ApiError(413, "file_too_large",
                               f"{upload.filename!r} is larger than {max_bytes // (1024 * 1024)} MB.")
            if len(head) < 1024:
                head += chunk[:1024 - len(head)]
            sha.update(chunk)
            fh.write(chunk)
    if size == 0:
        raise ApiError(422, "empty_file", f"{upload.filename!r} is empty.")
    if b"%PDF-" not in head:
        raise ApiError(415, "unsupported_media_type", f"{upload.filename!r} is not a PDF.")
    return {"filename": _safe_filename(upload.filename), "path": path, "file_hash": sha.hexdigest(), "file_size": size}


def ingest_file(store: Store, received: dict, config: PipelineConfig | None = None) -> tuple[dict, bool]:
    """Phase 1 for one received file. Same content -> same document (returned, not reprocessed)."""
    document_id = document_id_for(received["file_hash"])
    doc_dir = store.document_dir(document_id)
    with store.lock(document_id):
        existing = read_json(doc_dir / "manifest.json")
        if existing and existing.get("status") in ("completed", "completed_with_errors"):
            return existing, False
        if doc_dir.exists():
            shutil.rmtree(doc_dir)                  # an earlier attempt that did not finish
        try:
            manifest = process_document(received["path"], store.documents, config, document_id=document_id)
        except DocumentValidationError:
            shutil.rmtree(doc_dir, ignore_errors=True)
            raise
        manifest["source_file"] = received["filename"]     # the client's name, kept in the manifest only
        write_manifest(manifest, doc_dir / "manifest.json")
        return manifest, True


def set_document_unit(store: Store, document_id: str, unit: str | None) -> None:
    """Record the unit a person gave for a document ("lakhs", ...); None or "" = as printed."""
    with store.lock(document_id):
        settings = store.document_settings(document_id)
        if unit:
            settings["unit"] = unit
        else:
            settings.pop("unit", None)
        store.save_document_settings(document_id, settings)


def document_view(store: Store, manifest: dict) -> dict:
    document_id = manifest["document_id"]
    extracted = store.extracted(document_id)
    extraction = None
    if extracted:
        profile = extracted.get("document_profile") or {}
        totals = extracted.get("totals") or {}
        extraction = {
            "status": extracted.get("status"),
            "generated_at": extracted.get("generated_at"),
            "model": extracted.get("model"),
            "pages_completed": totals.get("completed"),
            "pages_failed": totals.get("failed"),
            "cells": len(extracted.get("cells", [])),
            "cells_needing_review": totals.get("cells_needing_review"),
            "company_name": profile.get("company_name"),
            "statement_basis": profile.get("statement_basis"),
            "fiscal_years": profile.get("fiscal_years", []),
            "year_basis": profile.get("year_basis") or {},
            "currency": profile.get("currency"),
            "unit_multiplier": profile.get("unit_multiplier"),
            "unit_source": profile.get("unit_source"),
        }
    return {
        "document_id": document_id,
        "filename": manifest.get("source_file"),
        "file_hash": manifest.get("file_hash"),
        "file_size": manifest.get("file_size"),
        "total_pages": manifest.get("total_pages"),
        "status": manifest.get("status"),
        "page_type_counts": manifest.get("page_type_counts", {}),
        "warnings": manifest.get("warnings", []),
        "created_at": manifest.get("created_at"),
        "unit": store.document_settings(document_id).get("unit"),
        "extraction": extraction,
        "links": {"self": f"/v1/documents/{document_id}"},
    }


# =========================================================================== extraction jobs (Phase 2 + 3)

class ExtractionJobs:
    """Runs extraction jobs in a small thread pool; job state is saved after every step,
    so a client can poll it and it survives a restart (unfinished jobs are then marked failed)."""

    def __init__(self, store: Store, settings: ApiSettings,
                 gemini_settings: Callable[[], GeminiSettings] = GeminiSettings.from_env,
                 gemini_client: Callable[[], object] | None = None,
                 extraction_config: ExtractionConfig | None = None) -> None:
        self.store = store
        self.gemini_settings = gemini_settings
        self.gemini_client = gemini_client           # tests inject a fake; None = the real Gemini client
        self.extraction_config = extraction_config or ExtractionConfig()
        self._pool = ThreadPoolExecutor(settings.workers, thread_name_prefix="extraction") if settings.workers > 0 else None
        self._lock = threading.Lock()
        self._active: dict[str, dict] = {}           # extraction id -> job (served from memory while it runs)

    # ------------------------------------------------------------------ lifecycle
    def recover(self) -> int:
        n = 0
        for job in self.store.extraction_jobs():
            if job["status"] in (QUEUED, RUNNING):
                job.update(status=FAILED, finished_at=now(), stage=None,
                           error={"code": "interrupted", "message": "The server stopped before the job finished. "
                                                                    "Submit it again; finished pages are reused."})
                self.store.save_extraction(job)
                n += 1
        return n

    def shutdown(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def documents_in_use(self) -> set[str]:
        with self._lock:
            return {d for job in self._active.values() for d in job["request"]["document_ids"]}

    def get(self, extraction_id: str) -> dict:
        with self._lock:
            job = self._active.get(extraction_id)
            if job is not None:
                return copy.deepcopy(job)
        return self.store.extraction(extraction_id)

    def list(self) -> list[dict]:
        with self._lock:
            active = {k: copy.deepcopy(v) for k, v in self._active.items()}
        jobs = [active.get(j["extraction_id"], j) for j in self.store.extraction_jobs()]
        return jobs

    # ------------------------------------------------------------------ submit
    def submit(self, document_ids: list[str], *, pages: list[int] | None = None, force: bool = False,
               dry_run: bool = False, ingestion_id: str | None = None) -> dict:
        pages_total = 0
        for document_id in document_ids:
            manifest = self.store.manifest(document_id)
            if manifest.get("status") not in ("completed", "completed_with_errors"):
                raise ApiError(409, "document_not_ready", f"Document {document_id} did not finish ingestion.")
            pages_total += len(pages) if pages else (manifest.get("total_pages") or 0)
        job = {
            "extraction_id": new_id("ext"),
            "status": QUEUED,
            "stage": None,
            "created_at": now(), "started_at": None, "finished_at": None,
            "request": {"document_ids": document_ids, "ingestion_id": ingestion_id, "pages": pages,
                        "force": force, "dry_run": dry_run},
            "progress": {"documents_total": len(document_ids), "documents_completed": 0, "current_document": None,
                         "pages_total": pages_total, "pages_completed": 0, "current_page": None,
                         "percent": 0, "message": "Waiting to start"},
            "documents": [],
            "result": None,
            "error": None,
        }
        with self._lock:
            self.store.save_extraction(job)
            self._active[job["extraction_id"]] = job
        logger.info("Extraction %s queued (%d documents, dry_run=%s)", job["extraction_id"], len(document_ids), dry_run)
        snapshot = copy.deepcopy(job)
        if self._pool:
            self._pool.submit(self._run, job)
        else:
            self._run(job)
            snapshot = self.get(job["extraction_id"])
        return snapshot

    # ------------------------------------------------------------------ run
    def _save(self, job: dict, **changes) -> None:
        with self._lock:
            job.update(changes)
            self.store.save_extraction(job)

    def _progress(self, job: dict, stage: str | None = None, **changes) -> None:
        """Update the progress fields, the overall percent and the plain-language message."""
        with self._lock:
            if stage:
                job["stage"] = stage
            pr = job["progress"]
            pr.update(changes)
            dry_run = job["request"]["dry_run"]
            share = 100 if dry_run else 90                  # reading pages is most of the work
            read = share * pr["pages_completed"] / pr["pages_total"] if pr["pages_total"] else 0
            if job["stage"] == "extracting":
                pr["percent"] = int(read)
                if pr["current_page"]:
                    doc_no = min(pr["documents_completed"] + 1, pr["documents_total"])
                    pr["message"] = (f"{'Planning' if dry_run else 'Reading'} page {pr['current_page']} of "
                                     f"{pr['current_document_pages']} (document {doc_no} of {pr['documents_total']})")
            elif job["stage"] == "building_case":
                pr.update(percent=92, message="Combining the documents by fiscal year")
            elif job["stage"] == "filling_spreadsheet":
                pr.update(percent=96, message="Filling the spreadsheet and checking its totals")
            self.store.save_extraction(job)

    def _run(self, job: dict) -> None:
        ext_id = job["extraction_id"]
        req = job["request"]
        self._save(job, status=RUNNING, started_at=now(), stage="extracting")
        try:
            settings = self.gemini_settings()
            client = self.gemini_client() if self.gemini_client else None
            documents = []
            for document_id in req["document_ids"]:
                self._progress(job, "extracting", current_document=document_id,
                               message="Preparing the pages (orientation and routing)")
                base = job["progress"]["pages_completed"]

                def on_page(event: dict, base=base) -> None:
                    self._progress(job, pages_completed=base + event["done"], current_page=event["page"],
                                   current_document_pages=event["total"])

                doc_dir = self.store.document_dir(document_id)
                unit = UNIT_CHOICES.get(self.store.document_settings(document_id).get("unit"))
                with self.store.lock(document_id):     # two jobs never write the same page cache at once
                    doc = run_extraction(doc_dir, settings, self.extraction_config, client=client,
                                         dry_run=req["dry_run"], pages=set(req["pages"]) if req["pages"] else None,
                                         force=req["force"], progress=on_page, unit_override=unit)
                documents.append((doc_dir, doc))
                with self._lock:
                    job["documents"].append(_document_result(doc))
                self._progress(job, documents_completed=job["progress"]["documents_completed"] + 1)
            self._progress(job, current_document=None, current_page=None)

            if req["dry_run"]:
                job["progress"].update(percent=100, message="Done: pages planned, nothing sent to the model")
                self._save(job, status=SUCCEEDED, stage=None, finished_at=now(),
                           result={"dry_run": True, "estimated_cost_usd": 0.0})
                return
            if all(doc.get("status") == "failed" for _, doc in documents):
                raise _JobError("extraction_failed", "No page of any document could be extracted.")

            self._progress(job, "building_case")
            ext_dir = self.store.extraction_dir(ext_id)
            case = build_case(documents, ext_id, ext_dir)
            self._progress(job, "filling_spreadsheet")
            report = fill_spreadsheet(case, ext_dir / SPREADSHEET_FILE)
            job["progress"].update(percent=100, message="Done: the spreadsheet is ready")
            self._save(job, status=SUCCEEDED, stage=None, finished_at=now(), result=_result(case, report, job))
            logger.info("Extraction %s succeeded (%d cells written)", ext_id, report["cells_written"])
        except _JobError as exc:
            self._fail(job, exc.code, str(exc))
        except GeminiConfigError:
            self._fail(job, "gemini_not_configured", "The extraction model cannot be used with the server's "
                                                     "configuration (GEMINI_API_KEY missing or rejected, or "
                                                     "GEMINI_MODEL unavailable).")
        except GeminiCallError as exc:
            self._fail(job, "gemini_error", f"The extraction model call failed (status {exc.code}). Retry later.")
        except Phase1OutputError:
            self._fail(job, "document_not_ready", "A document's ingestion output is missing or incomplete.")
        except Exception:
            logger.exception("Extraction %s failed", ext_id)
            self._fail(job, "internal_error", "The job failed unexpectedly. Quote the extraction_id.")
        finally:
            with self._lock:
                self._active.pop(ext_id, None)

    def _fail(self, job: dict, code: str, message: str) -> None:
        logger.warning("Extraction %s failed: %s", job["extraction_id"], code)
        job["progress"]["message"] = f"Failed: {message}"
        self._save(job, status=FAILED, finished_at=now(), error={"code": code, "message": message})


class _JobError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _document_result(doc: dict) -> dict:
    totals = doc.get("totals") or {}
    profile = doc.get("document_profile") or {}
    return {
        "document_id": doc["document_id"],
        "status": doc.get("status"),
        "pages": totals.get("pages"),
        "pages_completed": totals.get("completed"),
        "pages_failed": totals.get("failed"),
        "pages_planned": totals.get("planned"),
        "pages_reused_from_cache": totals.get("reused_from_cache"),
        "cells_needing_review": totals.get("cells_needing_review"),
        "statement_basis": profile.get("statement_basis"),
        "fiscal_years": profile.get("fiscal_years", []),
        "estimated_cost_usd": (totals.get("this_run") or {}).get("estimated_cost_usd"),
    }


def _result(case: dict, report: dict, job: dict) -> dict:
    ext_id = job["extraction_id"]
    checks = Counter(c["status"] for c in report["checks"])
    costs = [d["estimated_cost_usd"] for d in job["documents"] if d["estimated_cost_usd"] is not None]
    return {
        "company_name": case.get("company_name"),
        "case_status": case["status"],
        "periods": [{"fiscal_year": p["fiscal_year"], "source_document": p["source_document"],
                     "statement_basis": p["statement_basis"], "role": p["role"]} for p in case["periods"]],
        "conflicts": len(case["conflicts"]),
        "warnings": case["warnings"],
        "spreadsheet": {
            "status": report["status"],
            "columns": [{"fiscal_year": c["fiscal_year"], "column": c["column"], "basis": c["basis"],
                         "source_document": c["source_document"]} for c in report["columns"]],
            "cells_written": report["cells_written"],
            "checks": dict(checks),
            "unmapped_lines": len(report["unmapped"]),
            "years_not_filled": report.get("years_not_filled", []),
            "download_url": f"/v1/extractions/{ext_id}/spreadsheet",
        },
        "estimated_cost_usd": round(sum(costs), 6) if costs else None,
    }


def job_view(job: dict) -> dict:
    ext_id = job["extraction_id"]
    links = {"self": f"/v1/extractions/{ext_id}"}
    if job["status"] == SUCCEEDED and not job["request"]["dry_run"]:
        links.update(spreadsheet=f"/v1/extractions/{ext_id}/spreadsheet",
                     report=f"/v1/extractions/{ext_id}/report",
                     cells=f"/v1/extractions/{ext_id}/cells")
    return {**job, "links": links}


def case_for(store: Store, job: dict) -> dict:
    if job["status"] != SUCCEEDED or job["request"]["dry_run"]:
        raise ApiError(409, "result_not_ready", f"Extraction {job['extraction_id']} has no result yet "
                                                f"(status: {job['status']}).")
    case = read_json(store.extraction_dir(job["extraction_id"]) / "cases" / job["extraction_id"] / "case.json")
    if case is None:
        raise ApiError(410, "result_gone", "The result of this extraction is no longer stored.")
    return case


def report_view(store: Store, job: dict) -> dict:
    case = case_for(store, job)
    report = read_json((store.extraction_dir(job["extraction_id"]) / SPREADSHEET_FILE).with_suffix(".json"))
    if report is None:
        raise ApiError(410, "result_gone", "The spreadsheet report is no longer stored.")
    report = {k: v for k, v in report.items() if k not in ("output", "template")}   # server paths
    report["conflict_details"] = case["conflicts"]
    report["warnings"] = case["warnings"]
    return report
