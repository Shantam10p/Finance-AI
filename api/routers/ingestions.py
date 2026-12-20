"""POST /v1/ingestions: upload one or more PDFs; each is validated and ingested (Phase 1)."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from extraction.periods import UNIT_CHOICES
from ingestion import DocumentValidationError

from ..deps import get_jobs, get_settings, get_store
from ..errors import ApiError
from ..models import Ingestion, Problem
from ..services import ExtractionJobs, document_view, ingest_file, job_view, receive_upload, set_document_unit
from ..settings import ApiSettings
from ..store import Store, new_id, now

router = APIRouter(prefix="/v1/ingestions", tags=["Ingestion"])
ERRORS = {s: {"model": Problem} for s in (401, 404, 409, 413, 415, 422)}


def _ingest_all(store: Store, received: list[dict]) -> tuple[list[dict], list[dict]]:
    results, errors = [], []
    for item in received:
        try:
            manifest, created = ingest_file(store, item)
            results.append({**document_view(store, manifest), "duplicate": not created})
        except DocumentValidationError as exc:
            message = str(exc).replace(str(item["path"]), item["filename"]).replace(item["path"].name, item["filename"])
            errors.append({"filename": item["filename"], "code": exc.code, "message": message})
    return results, errors


def _view(store: Store, jobs: ExtractionJobs, ingestion: dict) -> dict:
    documents = [{**document_view(store, store.manifest(d["document_id"])), "duplicate": d["duplicate"]}
                 for d in ingestion["documents"]]
    extraction = job_view(jobs.get(ingestion["extraction_id"])) if ingestion.get("extraction_id") else None
    return {"ingestion_id": ingestion["ingestion_id"], "created_at": ingestion["created_at"],
            "documents": documents, "extraction": extraction,
            "links": {"self": f"/v1/ingestions/{ingestion['ingestion_id']}"}}


@router.post("", status_code=201, response_model=Ingestion, responses=ERRORS,
             summary="Upload and ingest documents")
async def create_ingestion(
    response: Response,
    files: list[UploadFile] = File(..., description="One or more PDF files of the same customer "
                                                    "(e.g. audited and provisional statements)."),
    extract: bool = Form(False, description="Start the extraction job for these documents straight away."),
    dry_run: bool = Form(False, description="With extract: plan the extraction only, without calling the model."),
    units: list[str] | None = Form(None, description="Optional, one per file in the same order: the unit of a "
                                                      "document that prints none (" + ", ".join(UNIT_CHOICES) +
                                                      "), or an empty value for as printed. A printed unit still "
                                                      "wins. Years whose document has no printed or given unit are "
                                                      "not filled into the spreadsheet."),
    store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs),
    settings: ApiSettings = Depends(get_settings),
):
    """Validates every file (PDF signature, size, readable, not encrypted), then renders and classifies
    its pages. The request is all or nothing: if any file is rejected, the response is 422 and lists why.
    Uploading a file that was ingested before returns the same document (`duplicate: true`); sending
    `units` again replaces the unit recorded for it."""
    if len(files) > settings.max_files:
        raise ApiError(413, "too_many_files", f"At most {settings.max_files} files per ingestion.")
    if units is not None:
        if len(units) != len(files):
            raise ApiError(422, "units_mismatch", f"Give one unit per file: {len(files)} files, {len(units)} units.")
        unknown = sorted({u for u in units if u and u not in UNIT_CHOICES})
        if unknown:
            raise ApiError(422, "unknown_unit", f"Unknown unit {', '.join(unknown)}; use one of "
                                                f"{', '.join(UNIT_CHOICES)} or leave it empty.")
    folder = store.tmp / new_id("up")
    try:
        received = [await receive_upload(f, folder / str(i), settings.max_upload_bytes) for i, f in enumerate(files)]
        results, errors = await run_in_threadpool(_ingest_all, store, received)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if errors:
        raise ApiError(422, "documents_rejected", f"{len(errors)} of {len(files)} files could not be ingested.",
                       errors=errors)

    if units is not None:                   # before the job starts, so it reads the units
        for r, unit in zip(results, units):
            set_document_unit(store, r["document_id"], unit or None)
            r["unit"] = unit or None
    seen, documents = set(), []
    for r in results:                       # the same file twice in one request -> one document
        if r["document_id"] not in seen:
            seen.add(r["document_id"])
            documents.append({"document_id": r["document_id"], "duplicate": r["duplicate"]})
    ingestion = {"ingestion_id": new_id("ing"), "created_at": now(), "documents": documents, "extraction_id": None}
    store.save_ingestion(ingestion)
    if extract:
        job = await run_in_threadpool(jobs.submit, [d["document_id"] for d in documents],
                                      dry_run=dry_run, ingestion_id=ingestion["ingestion_id"])
        ingestion["extraction_id"] = job["extraction_id"]
        store.save_ingestion(ingestion)
    response.headers["Location"] = f"/v1/ingestions/{ingestion['ingestion_id']}"
    return _view(store, jobs, ingestion)


@router.get("/{ingestion_id}", response_model=Ingestion, responses=ERRORS, summary="Get an ingestion")
def get_ingestion(ingestion_id: str, store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs)):
    return _view(store, jobs, store.ingestion(ingestion_id))
