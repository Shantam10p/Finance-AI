"""Ingested documents: list, read, delete."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, Query, Response

from ..deps import get_jobs, get_store
from ..errors import ApiError
from ..models import Document, DocumentList, Problem
from ..services import ExtractionJobs, document_view
from ..store import Store

router = APIRouter(prefix="/v1/documents", tags=["Documents"])
ERRORS = {s: {"model": Problem} for s in (401, 404, 409)}


@router.get("", response_model=DocumentList, responses=ERRORS, summary="List documents")
def list_documents(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                   store: Store = Depends(get_store)):
    views = [document_view(store, store.manifest(d)) for d in store.document_ids()]
    views.sort(key=lambda v: v["created_at"] or "", reverse=True)
    return {"items": views[offset:offset + limit], "total": len(views), "limit": limit, "offset": offset}


@router.get("/{document_id}", response_model=Document, responses=ERRORS, summary="Get a document")
def get_document(document_id: str, store: Store = Depends(get_store)):
    return document_view(store, store.manifest(document_id))


@router.delete("/{document_id}", status_code=204, responses=ERRORS, summary="Delete a document")
def delete_document(document_id: str, store: Store = Depends(get_store), jobs: ExtractionJobs = Depends(get_jobs)):
    """Deletes the stored PDF, its page images and its extraction results.
    Spreadsheets already produced from it are kept."""
    store.manifest(document_id)                              # 404 if unknown
    if document_id in jobs.documents_in_use():
        raise ApiError(409, "document_in_use", "An extraction job is using this document; try again when it ends.")
    with store.lock(document_id):
        shutil.rmtree(store.document_dir(document_id))
    return Response(status_code=204)
