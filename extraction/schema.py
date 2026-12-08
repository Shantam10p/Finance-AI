"""Structured-output schema for one page, shared by Gemini (as JSON Schema) and by
response validation (as Pydantic models).

Design rules:
- The model transcribes; it never computes. Every cell carries ``raw_text`` exactly
  as printed plus a ``status``. Numeric values are parsed afterwards by our own
  deterministic code (see validation.py), so figures cannot be silently "corrected".
- Zero, dash, blank, missing and unreadable are distinct statuses.
- Page numbers and source files are added by the pipeline, not by the model.

Two layers:
- ``PageExtraction`` and friends: what Gemini must return (its response schema). Unchanged
  since 1.0, so earlier cached results stay valid.
- ``OutputPage`` and friends: the common per-page output written by every mode (gemini,
  local, hybrid). It is a superset: parsed ``value``, source coordinates (``bbox``, pixels in
  the prepared image), OCR ``confidence``, ``needs_review`` and ``extraction_method``.
  Semantic fields (statement_type, row_type, period, ...) are nullable here because local
  OCR cannot identify them reliably and must leave them unset rather than guess.
"""

from __future__ import annotations

import copy
import hashlib
import json
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.1"   # output schema; 1.1 added provenance fields and nullable semantics


class StatementType(str, Enum):
    statement_of_financial_position = "statement_of_financial_position"
    statement_of_profit_or_loss = "statement_of_profit_or_loss"
    statement_of_comprehensive_income = "statement_of_comprehensive_income"
    statement_of_cash_flows = "statement_of_cash_flows"
    statement_of_changes_in_equity = "statement_of_changes_in_equity"
    notes_to_financial_statements = "notes_to_financial_statements"
    accounting_policies = "accounting_policies"
    supporting_schedule = "supporting_schedule"
    auditor_report = "auditor_report"
    management_or_directors_report = "management_or_directors_report"
    cover_or_contents = "cover_or_contents"
    other = "other"


class CellStatus(str, Enum):
    number = "number"          # a printed non-zero numeric amount
    zero = "zero"              # printed 0 / 0.00
    dash = "dash"              # printed "-" or a dash used as nil
    blank = "blank"            # cell exists in the table but nothing is printed
    text = "text"              # non-numeric content (e.g. "Ordinary shares", "Nil")
    unreadable = "unreadable"  # something is printed but cannot be read
    ambiguous = "ambiguous"    # readable but uncertain (e.g. 1,234 vs 1,284)
    missing = "missing"        # expected but not present on the page (cut off, torn)


class RowType(str, Enum):
    heading = "heading"
    line_item = "line_item"
    subtotal = "subtotal"
    total = "total"
    other = "other"


class Cell(BaseModel):
    column_index: int = Field(description="0-based index into the table's columns.")
    raw_text: str = Field(description="Exactly as printed, including commas, parentheses, minus "
                                      "signs and symbols. Empty string if blank.")
    status: CellStatus


class Row(BaseModel):
    label: str = Field(description="Row label exactly as printed; empty string if none.")
    note_ref: str | None = Field(description="Note reference printed for this row, if any.")
    row_type: RowType
    cells: list[Cell] = Field(description="One cell per value column, in column order.")


class Column(BaseModel):
    column_index: int
    header: str = Field(description="Header exactly as printed; join stacked header lines with ' | '.")
    period: str | None = Field(description="Reporting period/date this column refers to, as printed.")


class Table(BaseModel):
    title: str | None = Field(description="Table or schedule title as printed.")
    statement_type: StatementType
    currency: str | None = Field(description="Currency as printed or stated for this table, e.g. 'NPR', 'Rs.'.")
    unit: str | None = Field(description="Scale as printed, e.g. 'in NPR', \"in '000\". Null if not stated.")
    columns: list[Column] = Field(description="Value columns only; the row label column is not included.")
    rows: list[Row]
    continued_from_previous_page: bool
    continues_on_next_page: bool


class Note(BaseModel):
    note_ref: str | None = Field(description="Note number as printed, e.g. '3.7'.")
    title: str | None
    text: str = Field(description="The note's narrative text, verbatim, excluding tables extracted above.")


class Issue(BaseModel):
    location: str = Field(description="Where on the page, e.g. table title and row label.")
    raw_text: str | None
    issue: str = Field(description="What is unreadable, ambiguous, cut off or inconsistent.")


class PageExtraction(BaseModel):
    statement_type: StatementType = Field(description="Main content type of the page.")
    statement_title: str | None = Field(description="Main title as printed.")
    company_name: str | None = Field(description="As printed on this page; null if absent.")
    company_details: str | None = Field(description="Address, registration or PAN numbers as printed.")
    reporting_periods: list[str] = Field(description="Periods/dates printed on the page, verbatim.")
    currency: str | None
    unit: str | None
    tables: list[Table]
    notes: list[Note]
    issues: list[Issue]
    content_complete: bool = Field(description="False if any financial content on the page could "
                                                "not be fully captured.")


# --------------------------------------------------------------------------- common output

BBox = list[float]  # [x0, y0, x1, y1] in pixels of the prepared image (see page record)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OutputCell(_Out):
    column_index: int
    raw_text: str
    status: CellStatus
    value: float | None = None          # parsed by our code from raw_text, never by a model
    bbox: BBox | None = None
    confidence: float | None = None     # OCR recognition score; not a guarantee of accuracy
    needs_review: bool = False


class OutputRow(_Out):
    label: str
    note_ref: str | None
    row_type: RowType | None            # None: not identified (local OCR)
    cells: list[OutputCell]
    bbox: BBox | None = None


class OutputColumn(_Out):
    column_index: int
    header: str
    period: str | None


class OutputTable(_Out):
    title: str | None
    statement_type: StatementType | None
    currency: str | None
    unit: str | None
    columns: list[OutputColumn]
    rows: list[OutputRow]
    continued_from_previous_page: bool | None
    continues_on_next_page: bool | None
    bbox: BBox | None = None
    extraction_method: str | None = None


class OutputPage(_Out):
    statement_type: StatementType | None
    statement_title: str | None
    company_name: str | None
    company_details: str | None
    reporting_periods: list[str]
    currency: str | None
    unit: str | None
    tables: list[OutputTable]
    notes: list[Note]
    issues: list[Issue]
    content_complete: bool | None       # None: not assessed (local OCR)
    extraction_method: str | None = None


def _inline_refs(schema: dict) -> dict:
    """Return the JSON Schema with $defs inlined, for the widest structured-output support."""
    defs = schema.get("$defs", {})

    def resolve(node, field_map: bool = False):
        # field_map: node is a "properties" mapping, whose keys are field names (a field may be
        # called "title"); elsewhere "title" is Pydantic metadata and is dropped.
        if isinstance(node, dict):
            if "$ref" in node and not field_map:
                return resolve(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: resolve(v, field_map=(k == "properties" and not field_map)) for k, v in node.items()
                    if field_map or k not in ("$defs", "title")}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


def response_json_schema() -> dict:
    return _inline_refs(PageExtraction.model_json_schema())


def schema_fingerprint() -> str:
    return hashlib.sha256(json.dumps(response_json_schema(), sort_keys=True).encode()).hexdigest()[:16]
