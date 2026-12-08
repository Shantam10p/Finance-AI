"""Extraction jobs: extract every document, combine them into one case, fill the spreadsheet."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..deps import get_jobs, get_store
from ..errors import ApiError
from ..models import CellPage, Extraction, ExtractionList, ExtractionRequest, JobStatus, Problem
from ..services import SPREADSHEET_FILE, ExtractionJobs, case_for, job_view, report_view
from ..store import Store

router = APIRouter(prefix="/v1/extractions", tags=["Extraction"])
ERRORS = {s: {"model": Problem} for s in (401, 404, 409, 410, 422)}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post("", status_code=202, response_model=Extraction, responses=ERRORS, summary="Start an extraction")
async def create_extraction(body: ExtractionRequest, response: Response,
                            store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs)):
    """Starts a job and answers at once (202). Poll `GET /v1/extractions/{id}` until `status` is
    `succeeded` or `failed`, then download the spreadsheet.

    Pages already extracted are reused from the cache, so submitting again costs nothing unless
    `force` is set."""
    if body.ingestion_id:
        document_ids = [d["document_id"] for d in store.ingestion(body.ingestion_id)["documents"]]
    else:
        document_ids = list(dict.fromkeys(body.document_ids))
    for document_id in document_ids:
        store.manifest(document_id)                          # 404 if unknown
    if body.pages and len(document_ids) > 1:
        raise ApiError(422, "pages_need_one_document", "pages can only be given for a single document.")
    job = await run_in_threadpool(jobs.submit, document_ids, pages=body.pages, force=body.force,
                                  dry_run=body.dry_run, ingestion_id=body.ingestion_id)
    response.headers["Location"] = f"/v1/extractions/{job['extraction_id']}"
    response.headers["Retry-After"] = "5"
    return job_view(job)


@router.get("", response_model=ExtractionList, responses=ERRORS, summary="List extractions")
def list_extractions(status: JobStatus | None = None, limit: int = Query(50, ge=1, le=200),
                     offset: int = Query(0, ge=0), jobs: ExtractionJobs = Depends(get_jobs)):
    items = [j for j in jobs.list() if status is None or j["status"] == status]
    return {"items": [job_view(j) for j in items[offset:offset + limit]], "total": len(items),
            "limit": limit, "offset": offset}


@router.get("/{extraction_id}", response_model=Extraction, responses=ERRORS, summary="Get an extraction")
def get_extraction(extraction_id: str, response: Response, jobs: ExtractionJobs = Depends(get_jobs)):
    job = jobs.get(extraction_id)
    if job["status"] in ("queued", "running"):
        response.headers["Retry-After"] = "5"
    return job_view(job)


@router.get("/{extraction_id}/spreadsheet", response_class=FileResponse, responses={
    200: {"content": {XLSX: {}}, "description": "The filled spreadsheet."}, **ERRORS},
    summary="Download the filled spreadsheet")
def download_spreadsheet(extraction_id: str, store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs)):
    """The bank's template with the figures entered (input cells only; template formulas untouched),
    plus a Sources sheet (where every figure came from) and a Review sheet (checks and open points)."""
    job = jobs.get(extraction_id)
    case_for(store, job)                                     # 409 until the job has succeeded
    path = store.extraction_dir(extraction_id) / SPREADSHEET_FILE
    if not path.is_file():
        raise ApiError(410, "result_gone", "The spreadsheet of this extraction is no longer stored.")
    return FileResponse(path, media_type=XLSX, filename=f"{extraction_id}_spread.xlsx")


@router.get("/{extraction_id}/report", responses=ERRORS, summary="Spreadsheet checks and review points")
def get_report(extraction_id: str, store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs)):
    """The same content as the Review sheet, as JSON: template totals checked against the printed
    totals, lines not placed, conflicts between documents, notes and warnings."""
    return report_view(store, jobs.get(extraction_id))


@router.get("/{extraction_id}/cells", response_model=CellPage, responses=ERRORS, summary="Extracted cells")
def list_cells(
    extraction_id: str,
    document_id: str | None = None,
    fiscal_year: str | None = Query(None, examples=["2081/82"]),
    statement_type: str | None = Query(None, examples=["statement_of_financial_position"]),
    needs_review: bool | None = None,
    selected: bool | None = Query(None, description="Only cells from the document chosen for their fiscal year."),
    limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
    store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs),
):
    """Every table cell read from the documents, with its page, row, column, printed text,
    parsed value, amount in currency units and fiscal year."""
    cells = case_for(store, jobs.get(extraction_id))["cells"]
    filters = {"document_id": document_id, "fiscal_year": fiscal_year, "statement_type": statement_type,
               "needs_review": needs_review, "selected": selected}
    for key, value in filters.items():
        if value is not None:
            cells = [c for c in cells if c.get(key) == value]
    return {"items": cells[offset:offset + limit], "total": len(cells), "limit": limit, "offset": offset}
