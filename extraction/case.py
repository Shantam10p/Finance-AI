"""A case: several documents for one customer, processed together and merged.

Each document is ingested and extracted on its own (own folder, own cache). The case then
decides, per fiscal year, which document supplies the figures, and records where documents
that cover the same year disagree. Nothing here calls a model.

Source precedence for a fiscal year, best first:
  1. statement basis of that year in the document (one document can hold a provisional year
     and projected years): audited > provisional = unaudited > projected > unknown
  2. the document's own current year over a comparative column of another document
  3. the newer document (its current fiscal year is later), e.g. a restated comparative
  4. the order the documents were given

Output: <output root>/cases/<case_id>/case.json
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from .config import ExtractionConfig, GeminiSettings
from .pipeline import PRIMARY_STATEMENTS, Phase1OutputError, _write_json, run_extraction

logger = logging.getLogger(__name__)
CASE_VERSION = "1.0"
BASIS_RANK = {"audited": 4, "provisional": 3, "unaudited": 3, "projected": 1, "unknown": 0}
_STATEMENT_GROUP = {"statement_of_financial_position": "financial_position",
                    "statement_of_profit_or_loss": "income", "statement_of_comprehensive_income": "income",
                    "statement_of_cash_flows": "cash_flows"}
AMOUNT_TOLERANCE = 1.0   # currency units; printed rounding differences below this are not conflicts


def _label_key(label: str) -> str:
    s = (label or "").lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def run_case(doc_dirs: list[Path], case_id: str | None, output_root: Path,
             settings: GeminiSettings | None = None, config: ExtractionConfig | None = None,
             client=None, force: bool = False) -> dict:
    """Extract every document (cached pages are reused) and build the case."""
    documents = []
    for doc_dir in doc_dirs:
        documents.append((Path(doc_dir), run_extraction(doc_dir, settings, config, client=client, force=force)))
    return build_case(documents, case_id, output_root)


def load_documents(doc_dirs: list[Path]) -> list[tuple[Path, dict]]:
    """Existing Phase 2 results, without running anything."""
    out = []
    for d in doc_dirs:
        path = Path(d) / "extraction" / "extracted_document.json"
        if not path.is_file():
            raise Phase1OutputError(f"No extraction results in {d}; run the extraction first")
        out.append((Path(d), json.loads(path.read_text(encoding="utf-8"))))
    return out


def default_case_id(documents: list[tuple[Path, dict]]) -> str:
    keys = {(doc.get("document_profile") or {}).get("company_key") for _, doc in documents} - {None, ""}
    if len(keys) == 1:
        return keys.pop()
    ids = ",".join(sorted(doc["document_id"] for _, doc in documents))
    return "case_" + hashlib.sha256(ids.encode()).hexdigest()[:8]


def build_case(documents: list[tuple[Path, dict]], case_id: str | None, output_root: Path) -> dict:
    case_id = case_id or default_case_id(documents)
    warnings: list[str] = []
    entries = []
    for order, (doc_dir, doc) in enumerate(documents):
        profile = doc.get("document_profile") or {}
        entries.append({
            "order": order,
            "document_id": doc["document_id"],
            "document_dir": str(doc_dir),
            "source_file": doc.get("source_file"),
            "file_hash": doc.get("file_hash"),
            "status": doc.get("status"),
            "company_name": profile.get("company_name"),
            "statement_basis": profile.get("statement_basis", "unknown"),
            "consolidated": profile.get("consolidated"),
            "currency": profile.get("currency"),
            "unit_multiplier": profile.get("unit_multiplier"),
            "unit_assumed": profile.get("unit_assumed"),
            "unit_source": profile.get("unit_source"),
            "fiscal_years": profile.get("fiscal_years", []),
            "year_basis": profile.get("year_basis") or {},
            "current_fiscal_year": profile.get("current_fiscal_year"),
            "estimated_cost_usd": ((doc.get("totals") or {}).get("this_run") or {}).get("estimated_cost_usd"),
            "warnings": profile.get("warnings", []),
        })
        name = doc["document_id"]
        if doc.get("status") not in ("completed",):
            warnings.append(f"{name}: extraction status is {doc.get('status')}")
        if profile.get("statement_basis", "unknown") == "unknown":
            warnings.append(f"{name}: statement basis not stated (audited/provisional/projected)")
        if not profile.get("fiscal_years"):
            warnings.append(f"{name}: no fiscal year found in its main statements")
        warnings += [f"{name}: {w}" for w in profile.get("warnings", [])]

    companies = {e["company_name"] for e in entries if e["company_name"]}
    keys = {(doc.get("document_profile") or {}).get("company_key") for _, doc in documents} - {None, ""}
    if len(keys) > 1:
        warnings.append(f"documents name different companies: {sorted(companies)}")
    currencies = {e["currency"] for e in entries if e["currency"]}
    if len(currencies) > 1:
        warnings.append(f"documents use different currencies: {sorted(currencies)}")

    periods = _assign_periods(entries)
    chosen = {p["fiscal_year"]: p["source_document"] for p in periods}
    by_id = {e["document_id"]: e for e in entries}
    cells = []
    for _, doc in documents:
        entry = by_id[doc["document_id"]]
        for c in doc.get("cells", []):
            fy = c.get("fiscal_year")
            cells.append({"document_id": doc["document_id"], "statement_basis": entry["statement_basis"],
                          **c, "selected": (chosen.get(fy) == doc["document_id"]) if fy else None})
    conflicts = _conflicts(documents, periods)
    if conflicts:
        warnings.append(f"{len(conflicts)} figures differ between documents for the same year (see conflicts)")

    case = {
        "case_version": CASE_VERSION,
        "case_id": case_id,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "needs_review" if warnings else "completed",
        "company_name": _company_name(entries, periods, keys),
        "documents": entries,
        # One entry per fiscal year: which document supplies it, and the alternatives.
        "periods": periods,
        "conflicts": conflicts,
        "warnings": warnings,
        # Every cell of every document; "selected" marks cells from the chosen source of their year.
        "cells": cells,
    }
    out_dir = Path(output_root) / "cases" / case_id
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "case.json", case)
    case["case_file"] = str(out_dir / "case.json")
    return case


def _assign_periods(entries: list[dict]) -> list[dict]:
    years = sorted({fy for e in entries for fy in e["fiscal_years"]})
    periods = []
    for fy in years:
        candidates = []
        for e in entries:
            if fy not in e["fiscal_years"]:
                continue
            # A document can mix bases by year (provisional beside projected columns).
            basis = e["year_basis"].get(fy, e["statement_basis"])
            role = ("current" if fy == e["current_fiscal_year"]
                    else "projection" if basis == "projected" else "comparative")
            candidates.append({"document_id": e["document_id"], "statement_basis": basis, "role": role,
                               "_key": (-BASIS_RANK.get(basis, 0), role != "current",
                                        _neg_year(e["current_fiscal_year"]), e["order"])})
        candidates.sort(key=lambda c: c["_key"])
        for c in candidates:
            del c["_key"]
        best = candidates[0]
        periods.append({"fiscal_year": fy, "source_document": best["document_id"],
                        "statement_basis": best["statement_basis"], "role": best["role"],
                        "alternatives": candidates[1:]})
    return periods


def _company_name(entries: list[dict], periods: list[dict], keys: set) -> str | None:
    """One name when every document names the same company (spelling aside): as printed in the
    document supplying the latest year. None when the documents name different companies."""
    names = [e["company_name"] for e in entries if e["company_name"]]
    if len(keys) > 1 or not names:
        return None
    latest = periods[-1]["source_document"] if periods else None
    return next((e["company_name"] for e in entries if e["document_id"] == latest and e["company_name"]), names[0])


def _neg_year(fy: str | None) -> int:
    return -int(fy[:4]) if fy else 0


def _primary_amounts(doc: dict, fy: str) -> dict[tuple[str, str], dict]:
    """First amount per (statement group, row label) in a document's main statements for one year."""
    out: dict[tuple[str, str], dict] = {}
    for c in doc.get("cells", []):
        group = _STATEMENT_GROUP.get(c.get("statement_type"))
        if (group and c.get("statement_type") in PRIMARY_STATEMENTS and c.get("fiscal_year") == fy
                and c.get("fiscal_year_from") == "column" and c.get("amount") is not None):
            out.setdefault((group, _label_key(c["row_label"])), c)
    return out


def _conflicts(documents: list[tuple[Path, dict]], periods: list[dict]) -> list[dict]:
    docs = {doc["document_id"]: doc for _, doc in documents}
    conflicts = []
    for p in periods:
        if not p["alternatives"]:
            continue
        chosen = _primary_amounts(docs[p["source_document"]], p["fiscal_year"])
        for alt in p["alternatives"]:
            other = _primary_amounts(docs[alt["document_id"]], p["fiscal_year"])
            shared = chosen.keys() & other.keys()
            alt["figures_compared"] = len(shared)      # same statement and row label in both
            for key in shared:
                a, b = chosen[key], other[key]
                if abs(a["amount"] - b["amount"]) > AMOUNT_TOLERANCE:
                    conflicts.append({
                        "fiscal_year": p["fiscal_year"], "statement": key[0], "row_label": a["row_label"],
                        "selected": {"document_id": p["source_document"], "page_number": a["page_number"],
                                     "raw_text": a["raw_text"], "amount": a["amount"]},
                        "other": {"document_id": alt["document_id"], "page_number": b["page_number"],
                                  "raw_text": b["raw_text"], "amount": b["amount"]},
                    })
                    alt["figures_differing"] = alt.get("figures_differing", 0) + 1
            alt.setdefault("figures_differing", 0)
    return conflicts
