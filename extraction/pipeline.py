"""Phase 2 orchestration over an existing Phase 1 output folder.

orientation -> routing -> (cache | Gemini -> validation -> optional image fallback)
-> extraction/page_NN.json -> extraction/extracted_document.json
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from PIL import Image

from .config import ExtractionConfig, GeminiSettings
from .gemini import GeminiCallError, GeminiExtractor, Usage
from .orientation import OrientationClassifier, correct_orientation
from .periods import currency_code, fiscal_year, header_basis, normalise_company, unit_multiplier
from .prompt import PROMPT_VERSION, build_prompt, prompt_fingerprint
from .routing import IMAGE_TEXT, SKIP, TEXT, Route, ink_fraction, route_page
from .schema import SCHEMA_VERSION, schema_fingerprint
from .validation import validate_response

logger = logging.getLogger(__name__)
PHASE2_VERSION = "0.3.0"
OUTPUT_DIR = "extraction"
REVIEW_STATUSES = ("ambiguous", "unreadable", "missing")
# Statements whose value columns are reporting periods (used for the document's fiscal years).
PRIMARY_STATEMENTS = ("statement_of_financial_position", "statement_of_profit_or_loss",
                      "statement_of_comprehensive_income", "statement_of_cash_flows")
_NOTE_IN_TITLE = re.compile(r"(?i)^\s*(?:note|schedule)?\s*[.:]?\s*(\d+(?:\.\d+)*)\b")


class Phase1OutputError(RuntimeError):
    pass


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_phase1(doc_dir: Path) -> dict:
    manifest_path = doc_dir / "manifest.json"
    if not manifest_path.is_file():
        raise Phase1OutputError(f"No Phase 1 manifest.json in {doc_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("status") not in ("completed", "completed_with_errors"):
        raise Phase1OutputError(f"Phase 1 did not complete for {doc_dir} (status: {manifest.get('status')})")
    return manifest


def run_extraction(
    doc_dir: str | Path,
    settings: GeminiSettings | None = None,
    config: ExtractionConfig | None = None,
    client=None,
    dry_run: bool = False,
    pages: set[int] | None = None,
    force: bool = False,
    progress: Callable[[dict], None] | None = None,
    unit_override: int | None = None,
) -> dict:
    """Run Phase 2 for one Phase 1 output folder and return extracted_document.json's content.

    ``dry_run`` performs orientation and routing only: nothing leaves the machine.
    ``client`` injects a Gemini client (used by tests). ``force`` ignores cached results.
    ``progress`` is called before each page with {"page", "done", "total"} and once at the
    end with page None (used by the API to report progress).
    ``unit_override`` is the document's unit as a multiplier (e.g. 100000 for lakhs), given by a
    person for a document that prints none; a printed unit still wins.
    """
    doc_dir = Path(doc_dir)
    settings = settings or GeminiSettings.from_env()
    config = config or ExtractionConfig()
    manifest = load_phase1(doc_dir)

    classifier = OrientationClassifier(config.orientation_model, config.orientation_min_confidence,
                                       config.orientation_min_margin)
    extractor = model_info = None
    if not dry_run:
        extractor = GeminiExtractor(settings, client=client)
        model_info = extractor.verify_model()
        logger.info("Using Gemini model %s", settings.model)

    out_dir = doc_dir / OUTPUT_DIR
    out_dir.mkdir(exist_ok=True)
    fingerprint = {"model": settings.model, "prompt": prompt_fingerprint(), "schema": schema_fingerprint(),
                   "thinking_level": settings.thinking_level, "media_resolution": settings.media_resolution}
    records, processed = [], set()
    total = sum(1 for p in manifest["pages"] if not pages or p["page_number"] in pages)
    for page in manifest["pages"]:
        n = page["page_number"]
        page_file = out_dir / f"page_{n:02d}.json"
        if pages and n not in pages:
            # Not selected this run: keep any earlier result so the document stays whole.
            if not dry_run and page_file.is_file():
                records.append(json.loads(page_file.read_text(encoding="utf-8")))
            continue
        if progress:
            progress({"page": n, "done": len(processed), "total": total})
        record = _process_page(doc_dir, page, classifier, extractor, settings, config, fingerprint, dry_run, force)
        if not dry_run:  # a dry run must not overwrite (and so invalidate) earlier results
            _write_json(page_file, record)
        logger.info("Page %d: route=%s status=%s", n, record["route"], record["status"])
        records.append(record)
        processed.add(n)

    if progress:
        progress({"page": None, "done": len(processed), "total": total})
    document = _document_summary(manifest, records, processed, settings, model_info, dry_run, unit_override)
    _write_json(out_dir / ("plan.json" if dry_run else "extracted_document.json"), document)
    return document


def _process_page(doc_dir: Path, page: dict, classifier: OrientationClassifier, extractor: GeminiExtractor | None,
                  settings: GeminiSettings, config: ExtractionConfig, fingerprint: dict,
                  dry_run: bool, force: bool) -> dict:
    n = page["page_number"]
    started = time.perf_counter()
    record: dict = {
        "page_number": n, "phase1_page_type": page.get("page_type"), "status": "processing",
        "route": None, "route_reason": None, "fallback_used": False, "fallback_reason": None,
        "orientation": None, "inputs": {}, "model": settings.model, "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION, "cache_key": None, "reused_from_cache": False,
        "usage": None, "timing_seconds": {"orientation": None, "gemini": None, "total": None},
        "warnings": [], "data": None, "error": None,
    }
    if page.get("status") != "completed" or not page.get("image_file"):
        record.update(status="failed", error={"code": "phase1_page_failed",
                                              "message": "Phase 1 produced no image for this page."})
        return record

    try:
        # 1. Orientation (Phase 1 already applied /Rotate; only content rotation is handled here).
        source_path = doc_dir / page["image_file"]
        with Image.open(source_path) as img:
            img.load()
            result = classifier.predict(img)
            prepared_rel = page["image_file"]
            correction = 0
            corrected_path = doc_dir / "prepared_images" / f"page_{n:02d}.png"
            if result.certain and result.angle:
                corrected_path.parent.mkdir(exist_ok=True)
                correct_orientation(img, result.angle).save(corrected_path, format="PNG")
                prepared_rel, correction = f"prepared_images/{corrected_path.name}", result.angle
            elif corrected_path.exists():
                corrected_path.unlink()  # stale correction from an earlier run
            if not result.certain:
                record["warnings"].append("orientation_uncertain")
            ink = ink_fraction(img)
        record["orientation"] = {**result.to_dict(), "pdf_rotation_already_applied": page.get("rotation_applied", 0),
                                 "correction_applied": correction, "prepared_image": prepared_rel}
        record["timing_seconds"]["orientation"] = round(time.perf_counter() - started, 2)

        # 2. Routing.
        text = ""
        if page.get("text_file"):
            text = (doc_dir / page["text_file"]).read_text(encoding="utf-8")
        route = route_page(page, text, ink, config)
        record.update(route=route.kind, route_reason=route.reason)
        if route.kind == SKIP:
            record["status"] = "skipped"
            return record
        image_bytes = (doc_dir / prepared_rel).read_bytes()  # original JPEG bytes when uncorrected
        mime = "image/jpeg" if prepared_rel.endswith(".jpg") else "image/png"
        record["inputs"] = _inputs(route, prepared_rel, page.get("text_file"), image_bytes, text)
        record["cache_key"] = _cache_key(fingerprint, route.kind, image_bytes if route.uses_image else None,
                                         text if route.uses_text else None)
        if dry_run:
            record["status"] = "planned"
            return record

        # 3. Reuse an earlier successful result for identical inputs, model, prompt and schema.
        cached = _load_cached(doc_dir / OUTPUT_DIR / f"page_{n:02d}.json", record["cache_key"])
        if cached and not force:
            cached.update(reused_from_cache=True, orientation=record["orientation"])
            return cached

        # 4. Extract, with one image fallback for text-only results that fail validation.
        gemini_started = time.perf_counter()
        usage = Usage()
        outcome = _call(extractor, route, text, image_bytes, mime, config, usage)
        if route.kind == TEXT and outcome.fallback_reason:
            record.update(fallback_used=True, fallback_reason=outcome.fallback_reason)
            fallback = Route(IMAGE_TEXT, "fallback after text-only validation failed")
            record["inputs"] = _inputs(fallback, prepared_rel, page.get("text_file"), image_bytes, text)
            outcome = _call(extractor, fallback, text, image_bytes, mime, config, usage)
        record["usage"] = usage.to_dict(settings)
        record["timing_seconds"]["gemini"] = round(time.perf_counter() - gemini_started, 2)
        record["warnings"] += outcome.warnings
        if outcome.error:
            record.update(status="failed", error={"code": "invalid_response", "message": outcome.error})
        else:
            record.update(status="completed", data=outcome.data)
    except GeminiCallError as exc:
        record.update(status="failed", error={"code": "api_error", "message": str(exc), "retries": exc.retries})
    except Exception as exc:  # noqa: BLE001 - one bad page must not stop the document
        logger.exception("Page %d failed", n)
        record.update(status="failed", error={"code": type(exc).__name__, "message": str(exc)[:200]})
    record["timing_seconds"]["total"] = round(time.perf_counter() - started, 2)
    return record


def _inputs(route: Route, image_rel: str, text_rel: str | None, image: bytes, text: str) -> dict:
    return {
        "image": image_rel if route.uses_image else None,
        "image_sha256": _sha(image) if route.uses_image else None,
        "text": text_rel if route.uses_text else None,
        "text_role": None if not route.uses_text else ("ocr_hint" if route.kind == "image+ocr_hint" else "native"),
    }


def _cache_key(fingerprint: dict, route: str, image: bytes | None, text: str | None) -> str:
    material = {**fingerprint, "route": route, "image": _sha(image) if image else None,
                "text": _sha(text.encode()) if text else None}
    return _sha(json.dumps(material, sort_keys=True).encode())


def _load_cached(path: Path, key: str) -> dict | None:
    if not path.is_file():
        return None
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return previous if previous.get("status") == "completed" and previous.get("cache_key") == key else None


class _Outcome:
    def __init__(self, data=None, warnings=None, fallback_reason=None, error=None):
        self.data, self.warnings, self.fallback_reason, self.error = data, warnings or [], fallback_reason, error


def _call(extractor: GeminiExtractor, route: Route, text: str, image: bytes, mime: str,
          config: ExtractionConfig, usage: Usage) -> _Outcome:
    result = extractor.extract(build_prompt(route.kind, text if route.uses_text else None),
                               image if route.uses_image else None, mime)
    usage.add(route.kind, result)
    checked = validate_response(result.text, route.kind, text if route.kind == TEXT else None, config)
    warnings = list(checked.warnings)
    if result.finish_reason and result.finish_reason not in ("STOP", "FinishReason.STOP"):
        warnings.append(f"finish_reason_{result.finish_reason.lower()}")
    return _Outcome(checked.data, warnings, checked.fallback_reason, checked.error)


def _document_summary(manifest: dict, records: list[dict], processed: set[int], settings: GeminiSettings,
                      model_info: dict | None, dry_run: bool, unit_override: int | None = None) -> dict:
    tables, notes, issues, companies, periods, cells = [], [], [], {}, {}, []
    totals = Usage()
    for r in records:
        if r.get("usage") and not r.get("reused_from_cache") and r["page_number"] in processed:
            u = r["usage"]
            totals.api_calls += u["api_calls"]
            totals.retries += u["retries"]
            totals.input_tokens += u["input_tokens"]
            totals.output_tokens += u["output_tokens"]
            totals.thinking_tokens += u["thinking_tokens"]
    completed = [r for r in records if r.get("data")]
    profile = document_profile(completed, unit_override)

    for r in completed:
        data = r["data"]
        n, image = r["page_number"], r["inputs"].get("image") or r["orientation"]["prepared_image"]
        for i, table in enumerate(data["tables"]):
            table = _normalise_table(table, data, profile)
            tables.append({"page_number": n, "table_index": i, "source_image": image, **table})
            headers = {c["column_index"]: c for c in table["columns"]}
            mult = table["unit_multiplier"]
            for ri, row in enumerate(table["rows"]):
                row_year = fiscal_year(row["label"])     # e.g. "32 Ashad 2083" rows in a PPE note
                for c in row["cells"]:
                    col = headers.get(c["column_index"], {})
                    value = c.get("value")
                    year, year_from = (col["fiscal_year"], "column") if col.get("fiscal_year") else                         ((row_year, "row_label") if row_year else (None, None))
                    cells.append({
                        "page_number": n, "table_index": i, "table_title": table.get("title"),
                        "note_number": table["note_number"], "statement_type": table.get("statement_type"),
                        "row_index": ri, "row_label": row["label"], "note_ref": row.get("note_ref"),
                        "row_type": row.get("row_type"), "column_index": c["column_index"],
                        "column_header": col.get("header"), "period": col.get("period"),
                        "fiscal_year": year, "fiscal_year_from": year_from,
                        "statement_basis": col.get("basis") or profile["statement_basis"],
                        "raw_text": c["raw_text"], "status": c["status"],
                        "value": value, "unit_multiplier": mult,
                        # Amount in currency units (e.g. rupees): printed value x stated unit.
                        "amount": round(value * mult, 2) if value is not None and mult else None,
                        "needs_review": c["status"] in REVIEW_STATUSES, "source_image": image,
                    })
        notes += [{"page_number": n, **note} for note in data["notes"]]
        issues += [{"page_number": n, **issue} for issue in data["issues"]]
        if data.get("company_name"):
            companies.setdefault(data["company_name"], []).append(n)
        for period in data.get("reporting_periods", []):
            periods.setdefault(period, []).append(n)

    statuses = [r["status"] for r in records]
    if dry_run:
        status = "planned"
    elif any(s == "failed" for s in statuses):
        status = "failed" if all(s in ("failed", "skipped") for s in statuses) else "completed_with_errors"
    else:
        status = "completed"
    return {
        "schema_version": SCHEMA_VERSION,
        "phase2_version": PHASE2_VERSION,
        "document_id": manifest["document_id"],
        "source_file": manifest["source_file"],
        "file_hash": manifest["file_hash"],
        "model": settings.model,
        "model_info": model_info,
        "prompt_version": PROMPT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": status,
        "totals": {
            "pages": len(records),
            "completed": statuses.count("completed"),
            "skipped": statuses.count("skipped"),
            "failed": statuses.count("failed"),
            "planned": statuses.count("planned"),
            "processed_this_run": len(processed),
            "reused_from_cache": sum(1 for r in records if r.get("reused_from_cache") and r["page_number"] in processed),
            "orientation_corrected": sum(1 for r in records if (r.get("orientation") or {}).get("correction_applied")),
            "cells_needing_review": sum(1 for c in cells if c["needs_review"]),
            "this_run": {k: v for k, v in totals.to_dict(settings).items() if k != "calls"},
        },
        "pages": [{
            "page_number": r["page_number"],
            "status": r["status"],
            "route": r["route"],
            "route_reason": r["route_reason"],
            "fallback_used": r["fallback_used"],
            "reused_from_cache": r["reused_from_cache"],
            "orientation_detected": (r.get("orientation") or {}).get("detected_angle"),
            "orientation_correction": (r.get("orientation") or {}).get("correction_applied"),
            "prepared_image": (r.get("orientation") or {}).get("prepared_image"),
            "statement_type": (r.get("data") or {}).get("statement_type"),
            "statement_basis": (r.get("data") or {}).get("statement_basis"),
            "estimated_cost_usd": (r.get("usage") or {}).get("estimated_cost_usd"),
            "timing_seconds": r.get("timing_seconds"),
            "warnings": r["warnings"],
            "error": r["error"],
            "extraction_file": f"{OUTPUT_DIR}/page_{r['page_number']:02d}.json",
        } for r in records],
        "document_profile": profile,
        "companies": [{"name": k, "pages": v} for k, v in companies.items()],
        "reporting_periods": [{"period": k, "fiscal_year": fiscal_year(k), "pages": v} for k, v in periods.items()],
        "tables": tables,
        "notes": notes,
        "issues": issues,
        # One row per table cell, flat and ready to load into a spreadsheet.
        "cells": cells,
    }


# --------------------------------------------------------------------------- normalisation (no model)

def _table_unit(table: dict, page: dict) -> tuple[int | None, str | None]:
    """Multiplier and currency stated for a table, falling back to the page."""
    mult = next((m for m in (unit_multiplier(table.get("unit")), unit_multiplier(page.get("unit")),
                             unit_multiplier(table.get("currency")), unit_multiplier(page.get("currency")))
                 if m), None)
    currency = next((c for c in (currency_code(table.get("currency")), currency_code(table.get("unit")),
                                 currency_code(page.get("currency")), currency_code(page.get("unit"))) if c), None)
    return mult, currency


def _page_basis(page: dict) -> str:
    return "audited" if page.get("statement_type") == "auditor_report" else (page.get("statement_basis") or "unknown")


def _column_fiscal_year(col: dict) -> str | None:
    return fiscal_year(col.get("period")) or fiscal_year(col.get("header"))


def _header_bases(table: dict) -> dict[int, tuple[str, str]]:
    """Basis printed in the column headers of a main statement: column_index -> (basis, source).

    A column without a basis word that is a later year than a column headed "Projected" is
    projected as well: one "Projected" label often spans several year columns."""
    if table.get("statement_type") not in PRIMARY_STATEMENTS:
        return {}
    out: dict[int, tuple[str, str]] = {}
    projected_years = []
    for col in table["columns"]:
        basis = header_basis(col.get("header")) or header_basis(col.get("period"))
        if basis:
            out[col["column_index"]] = (basis, "column_header")
            if basis == "projected" and _column_fiscal_year(col):
                projected_years.append(_column_fiscal_year(col))
    if projected_years:
        first = min(projected_years)
        for col in table["columns"]:
            fy = _column_fiscal_year(col)
            if col["column_index"] not in out and fy and fy > first:
                out[col["column_index"]] = ("projected", "after_projected_column")
    return out


def document_profile(records: list[dict], unit_override: int | None = None) -> dict:
    """Document-level facts derived deterministically from the page extractions.

    Statement basis is decided per fiscal year, because one page can mix bases (a provisional
    year beside projected years). For each year of the main statements: the basis printed in
    its column header, else the page's basis, else the document's (the most common page basis).

    Unit: as printed. ``unit_override`` (given by a person at upload) is used only when the
    document prints no unit; a printed unit wins and a disagreement is reported."""
    warnings: list[str] = []
    names: Counter = Counter()
    bases: dict[str, list[int]] = {}
    consolidated: set = set()
    currencies: Counter = Counter()
    multipliers: Counter = Counter()
    years: list[str] = []
    year_votes: dict[str, Counter] = {}
    for r in records:
        data, n = r["data"], r["page_number"]
        if data.get("company_name"):
            names[data["company_name"]] += 1
        page_basis = _page_basis(data)
        if page_basis != "unknown":
            bases.setdefault(page_basis, []).append(n)
        if data.get("consolidated") is not None:
            consolidated.add(data["consolidated"])
        for table in data["tables"]:
            mult, currency = _table_unit(table, data)
            if currency:
                currencies[currency] += 1
            if mult:
                multipliers[mult] += 1
            if table.get("statement_type") in PRIMARY_STATEMENTS:
                from_headers = _header_bases(table)
                for col in table["columns"]:
                    fy = _column_fiscal_year(col)
                    if fy:
                        years.append(fy)
                        votes = year_votes.setdefault(fy, Counter())
                        basis = from_headers.get(col["column_index"], (page_basis, "page"))[0]
                        if basis != "unknown":
                            votes[basis] += 1

    if not bases:
        basis = "unknown"
    else:
        basis = max(bases, key=lambda b: len(bases[b]))
        if len(bases) > 1:
            warnings.append(f"mixed statement basis on pages: {bases}")
    year_basis = {}
    for fy in sorted(set(years)):
        votes = year_votes.get(fy) or Counter()
        if len(votes) > 1:
            warnings.append(f"FY {fy}: columns give different bases {dict(votes)}")
        year_basis[fy] = votes.most_common(1)[0][0] if votes else basis
    # The current year is the latest one actually reported; projected years come after it.
    reported = [fy for fy, b in year_basis.items() if b != "projected"]
    current = max(reported) if reported else (max(year_basis) if year_basis else None)
    if current and year_basis.get(current, "unknown") != "unknown":
        basis = year_basis[current]
    if len(currencies) > 1:
        warnings.append(f"several currencies stated: {dict(currencies)}")
    if len(multipliers) > 1:
        warnings.append(f"several units stated: {dict(multipliers)}")
    if multipliers:
        unit, unit_source = multipliers.most_common(1)[0][0], "printed"
        if unit_override and unit_override not in multipliers:
            warnings.append(f"the unit given at upload (x{unit_override:,}) differs from the printed unit "
                            f"(x{unit:,}); the printed unit is used")
    elif unit_override:
        unit, unit_source = unit_override, "given_at_upload"
    else:
        unit, unit_source = 1, "assumed"
        warnings.append("no unit stated anywhere and none given at upload; amounts assumed to be in "
                        "currency units (x1)")
    unit_assumed = unit_source == "assumed"
    fiscal_years = sorted(set(years))
    company = names.most_common(1)[0][0] if names else None
    if len({normalise_company(n) for n in names}) > 1:
        warnings.append(f"different company names printed: {sorted(names)}")
    return {
        "company_name": company,
        "company_key": normalise_company(company) if company else None,
        "statement_basis": basis,          # of the current fiscal year
        "basis_pages": bases,
        "year_basis": year_basis,          # fiscal year -> basis, e.g. {"2083/84": "projected"}
        "consolidated": consolidated.pop() if len(consolidated) == 1 else None,
        "currency": currencies.most_common(1)[0][0] if currencies else None,
        "unit_multiplier": unit,
        "unit_source": unit_source,        # printed | given_at_upload | assumed
        "unit_assumed": unit_assumed,
        "fiscal_years": fiscal_years,
        "current_fiscal_year": current,
        "warnings": warnings,
    }


def _normalise_table(table: dict, page: dict, profile: dict) -> dict:
    mult, currency = _table_unit(table, page)
    note = table.get("note_number")
    if not note and table.get("title") and table.get("statement_type") in ("notes_to_financial_statements",
                                                                          "supporting_schedule"):
        m = _NOTE_IN_TITLE.match(table["title"])
        note = m.group(1) if m else None
    from_headers = _header_bases(table)
    page_basis = _page_basis(page)
    columns = []
    for c in table["columns"]:
        fy = _column_fiscal_year(c)
        if c["column_index"] in from_headers:
            basis, source = from_headers[c["column_index"]]
        elif page_basis != "unknown":
            basis, source = page_basis, "page"
        else:
            basis, source = profile["year_basis"].get(fy, profile["statement_basis"]), "document"
        columns.append({**c, "fiscal_year": fy, "basis": basis, "basis_from": source})
    return {**table, "note_number": note, "columns": columns,
            "currency_code": currency or profile["currency"],
            "unit_multiplier": mult or profile["unit_multiplier"]}
