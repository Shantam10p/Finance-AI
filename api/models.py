"""Request and response models (they also make the OpenAPI document at /openapi.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

JobStatus = Literal["queued", "running", "succeeded", "failed"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class Problem(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    code: str = Field(description="Stable error code for clients to branch on.")
    instance: str
    request_id: str | None = None


# --------------------------------------------------------------------------- documents and ingestions

class DocumentExtraction(_Out):
    status: str | None
    generated_at: str | None
    model: str | None
    pages_completed: int | None
    pages_failed: int | None
    cells: int
    cells_needing_review: int | None
    company_name: str | None
    statement_basis: str | None
    fiscal_years: list[str]
    year_basis: dict[str, str] = Field(default_factory=dict,
                                       description="Statement basis per fiscal year, e.g. {\"2083/84\": \"projected\"}.")
    currency: str | None
    unit_multiplier: int | None = None
    unit_source: str | None = Field(None, description="printed, given_at_upload or assumed (assumed years "
                                                      "are not filled into the spreadsheet).")


class Document(_Out):
    document_id: str = Field(examples=["doc_3f2a9c0d1e4b5a6c7d8e"])
    filename: str | None
    file_hash: str | None = Field(description="SHA-256 of the uploaded bytes.")
    file_size: int | None
    total_pages: int | None
    status: str = Field(description="Ingestion status: completed or completed_with_errors.")
    page_type_counts: dict[str, int]
    warnings: list[Any]
    created_at: str | None
    unit: str | None = Field(None, description="Unit given at upload for a document that prints none "
                                               "(rupees, thousands, lakhs, millions, crores).")
    extraction: DocumentExtraction | None = Field(description="Latest extraction of this document, if any.")
    links: dict[str, str]


class IngestedDocument(Document):
    duplicate: bool = Field(description="True when the same file was already ingested; it is reused, not reprocessed.")


class DocumentList(BaseModel):
    items: list[Document]
    total: int
    limit: int
    offset: int


# --------------------------------------------------------------------------- extractions

class ExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingestion_id: str | None = Field(None, description="Extract every document of this ingestion.")
    document_ids: list[str] | None = Field(None, min_length=1, max_length=20,
                                           description="Or name the documents. Their figures are combined "
                                                       "into one case and one spreadsheet.")
    pages: list[int] | None = Field(None, min_length=1, description="Only these pages (one document only).")
    force: bool = Field(False, description="Ignore cached page results and call the model again (costs money).")
    dry_run: bool = Field(False, description="Plan only: orientation and routing, nothing is sent to the model.")

    @model_validator(mode="after")
    def _one_source(self):
        if (self.ingestion_id is None) == (self.document_ids is None):
            raise ValueError("give exactly one of ingestion_id or document_ids")
        if self.pages and any(p < 1 for p in self.pages):
            raise ValueError("page numbers start at 1")
        return self


class Progress(_Out):
    percent: int = Field(0, ge=0, le=100, description="Overall progress of the job.")
    message: str = Field("", description="What is happening now, in plain language.")
    documents_total: int
    documents_completed: int
    current_document: str | None
    pages_total: int = 0
    pages_completed: int = 0
    current_page: int | None = None
    current_document_pages: int | None = Field(None, description="Pages being read in the current document.")


class JobError(BaseModel):
    code: str
    message: str


class Extraction(_Out):
    extraction_id: str = Field(examples=["ext_0123456789abcdef01234567"])
    status: JobStatus
    stage: Literal["extracting", "building_case", "filling_spreadsheet"] | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    request: dict[str, Any]
    progress: Progress
    documents: list[dict[str, Any]] = Field(description="Per-document outcome, as each finishes.")
    result: dict[str, Any] | None = Field(description="Case and spreadsheet summary once succeeded.")
    error: JobError | None
    links: dict[str, str]


class ExtractionList(BaseModel):
    items: list[Extraction]
    total: int
    limit: int
    offset: int


class Ingestion(_Out):
    ingestion_id: str = Field(examples=["ing_0123456789abcdef01234567"])
    created_at: str
    documents: list[IngestedDocument]
    extraction: Extraction | None = Field(description="The extraction job, when extract=true was sent.")
    links: dict[str, str]


class CellPage(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


# --------------------------------------------------------------------------- health

class Health(BaseModel):
    status: Literal["ok"]


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, bool]
    version: str
