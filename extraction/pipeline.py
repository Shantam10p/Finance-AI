"""Phase 2 orchestration over an existing Phase 1 output folder.

gemini : orientation -> routing -> (cache | Gemini -> validation -> optional image fallback)
local  : orientation -> blank check -> PaddleOCR PP-StructureV3 (cached in ocr/) -> ocr_convert
hybrid : orientation -> routing -> native text via Gemini, or local OCR -> hybrid.decide ->
         accept local | Gemini on structured OCR text | Gemini on the image

Outputs: <mode dir>/page_NN.json and <mode dir>/extracted_document.json, where the mode dir
is extraction/ (gemini, as before), extraction_local/ or extraction_hybrid/, so the three
modes can be compared on the same document.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from . import hybrid, ocr_convert
from .config import ExtractionConfig, GeminiSettings, mode_from_env
from .gemini import GeminiCallError, GeminiExtractor, Usage
from .local_ocr import LocalOCRUnavailable
from .orientation import OrientationClassifier, correct_orientation
from .prompt import PROMPT_VERSION, build_prompt, prompt_fingerprint
from .routing import IMAGE, IMAGE_TEXT, SKIP, TEXT, Route, ink_fraction, route_page
from .schema import SCHEMA_VERSION, OutputPage, schema_fingerprint
from .validation import validate_response

logger = logging.getLogger(__name__)
PHASE2_VERSION = "0.2.0"
LOCAL_OCR = "local_ocr"


def output_dir_name(mode: str) -> str:
    return "extraction" if mode == "gemini" else f"extraction_{mode}"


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
    mode: str | None = None,
    local_ocr=None,
) -> dict:
    """Run Phase 2 for one Phase 1 output folder and return extracted_document.json's content.

    ``mode``: gemini | local | hybrid (default: EXTRACTION_MODE, else gemini).
    ``dry_run`` performs orientation and routing only: nothing leaves the machine (in hybrid
    mode it also runs local OCR, which is local, to show which pages would go to Gemini).
    ``client`` / ``local_ocr`` inject a Gemini client / OCR engine (used by tests).
    ``force`` ignores cached results (Gemini responses and local OCR).
    """
    doc_dir = Path(doc_dir)
    settings = settings or GeminiSettings.from_env()
    config = config or ExtractionConfig()
    mode = mode or mode_from_env()
    if mode not in ("gemini", "local", "hybrid"):
        raise ValueError(f"Unknown extraction mode '{mode}'")
    manifest = load_phase1(doc_dir)

    classifier = OrientationClassifier(config.orientation_model, config.orientation_min_confidence,
                                       config.orientation_min_margin)
    extractor = model_info = None
    if not dry_run and mode != "local":
        extractor = GeminiExtractor(settings, client=client)
        model_info = extractor.verify_model()
        logger.info("Using Gemini model %s", settings.model)
    if local_ocr is None and mode != "gemini":
        from .local_ocr import LocalOCR  # Paddle itself is only imported when a page needs OCR
        local_ocr = LocalOCR()

    out_dir = doc_dir / output_dir_name(mode)
    out_dir.mkdir(exist_ok=True)
    fingerprint = {"model": settings.model, "prompt": prompt_fingerprint(), "schema": schema_fingerprint(),
                   "thinking_level": settings.thinking_level, "media_resolution": settings.media_resolution}
    records, processed = [], set()
    for page in manifest["pages"]:
        n = page["page_number"]
        page_file = out_dir / f"page_{n:02d}.json"
        if pages and n not in pages:
            # Not selected this run: keep any earlier result so the document stays whole.
            if not dry_run and page_file.is_file():
                records.append(json.loads(page_file.read_text(encoding="utf-8")))
            continue
        ctx = _PageContext(doc_dir, out_dir, mode, classifier, extractor, local_ocr, settings, config,
                           fingerprint, dry_run, force)
        record = _process_page(ctx, page)
        if not dry_run:  # a dry run must not overwrite (and so invalidate) earlier results
            _write_json(page_file, record)
        logger.info("Page %d: route=%s status=%s", n, record["route"], record["status"])
        records.append(record)
        processed.add(n)

    document = _document_summary(manifest, records, processed, settings, model_info, dry_run, mode)
    _write_json(out_dir / ("plan.json" if dry_run else "extracted_document.json"), document)
    return document


class _PageContext:
    def __init__(self, doc_dir, out_dir, mode, classifier, extractor, local_ocr, settings, config,
                 fingerprint, dry_run, force):
        self.doc_dir, self.out_dir, self.mode = doc_dir, out_dir, mode
        self.classifier, self.extractor, self.local_ocr = classifier, extractor, local_ocr
        self.settings, self.config, self.fingerprint = settings, config, fingerprint
        self.dry_run, self.force = dry_run, force


def _process_page(ctx: _PageContext, page: dict) -> dict:
    doc_dir, settings, config = ctx.doc_dir, ctx.settings, ctx.config
    n = page["page_number"]
    started = time.perf_counter()
    record: dict = {
        "page_number": n, "phase1_page_type": page.get("page_type"), "mode": ctx.mode, "status": "processing",
        "route": None, "route_reason": None, "extraction_method": None, "fallback_used": False,
        "fallback_reason": None, "orientation": None, "inputs": {},
        "model": settings.model if ctx.mode != "local" else None, "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION, "cache_key": None, "reused_from_cache": False,
        "local_ocr": None, "hybrid_decision": None, "usage": None,
        "timing_seconds": {"orientation": None, "local_ocr": None, "gemini": None, "total": None},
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
            result = ctx.classifier.predict(img)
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
        page_in = _PageInputs(page, prepared_rel, text, image_bytes, mime)

        if ctx.mode == "local":
            _local_page(ctx, record, page_in)
        elif ctx.mode == "hybrid":
            _hybrid_page(ctx, record, page_in, route)
        else:
            _gemini_page(ctx, record, page_in, route)
    except GeminiCallError as exc:
        record.update(status="failed", error={"code": "api_error", "message": str(exc), "retries": exc.retries})
    except LocalOCRUnavailable:
        raise  # a setup problem, not a page problem: stop with a clear message
    except Exception as exc:  # noqa: BLE001 - one bad page must not stop the document
        logger.exception("Page %d failed", n)
        record.update(status="failed", error={"code": type(exc).__name__, "message": str(exc)[:200]})
    if not record.get("reused_from_cache"):
        record["timing_seconds"]["total"] = round(time.perf_counter() - started, 2)
    return record


class _PageInputs:
    def __init__(self, page, prepared_rel, text, image_bytes, mime):
        self.page, self.prepared_rel, self.text = page, prepared_rel, text
        self.image_bytes, self.mime = image_bytes, mime

    @property
    def native_text(self) -> str | None:
        """The PDF's own text layer, used to cross-check OCR figures (digital pages only)."""
        return self.text if self.page.get("page_type") == "digital" and self.text.strip() else None


def _finish(record: dict, data: dict, method: str) -> None:
    """Stamp the extraction method and normalise to the common output schema."""
    data = dict(data, extraction_method=method)
    for table in data.get("tables", []):
        table["extraction_method"] = method
    record.update(status="completed", extraction_method=method,
                  data=OutputPage.model_validate(data).model_dump(mode="json"))


def _gemini_page(ctx: _PageContext, record: dict, p: _PageInputs, route: Route,
                 source_text: str | None = None, method: str | None = None) -> None:
    """The original Gemini flow: cache, call, validation, one image fallback for text routes.

    ``source_text`` replaces the PDF text for the structured-OCR route (hybrid mode)."""
    text = source_text if source_text is not None else p.text
    record["inputs"] = _inputs(route, p.prepared_rel, p.page.get("text_file"), p.image_bytes, text)
    if route.kind == hybrid.OCR_STRUCTURED:
        record["inputs"].update(text=f"ocr/page_{record['page_number']:02d}.json", text_role="structured_ocr")
    record["cache_key"] = _cache_key(ctx.fingerprint, route.kind, p.image_bytes if route.uses_image else None,
                                     text if (route.uses_text or route.kind == hybrid.OCR_STRUCTURED) else None)
    if ctx.dry_run:
        record["status"] = "planned"
        return

    # Reuse an earlier successful result for identical inputs, model, prompt and schema. Hybrid
    # mode also reuses gemini mode's result for a byte-identical request (same key), so the
    # same page is never paid for twice; the copied usage keeps the original cost visible.
    name = f"page_{record['page_number']:02d}.json"
    cached, source = _load_cached(ctx.out_dir / name, record["cache_key"]), "same_mode"
    if cached is None and ctx.mode == "hybrid":
        cached, source = _load_cached(ctx.doc_dir / output_dir_name("gemini") / name, record["cache_key"]), "gemini_mode"
    if cached and not ctx.force:
        record.update({k: cached[k] for k in ("status", "extraction_method", "fallback_used", "fallback_reason",
                                              "inputs", "usage", "data", "timing_seconds") if k in cached})
        record["warnings"] = list(dict.fromkeys(record["warnings"] + cached.get("warnings", [])))
        record.update(reused_from_cache=True, cache_source=source)
        if method and record.get("extraction_method") != method:
            _finish(record, record["data"], method)
        return

    started = time.perf_counter()
    usage = Usage()
    text_only = route.kind in (TEXT, hybrid.OCR_STRUCTURED)
    outcome = _call(ctx.extractor, route, text, p.image_bytes, p.mime, ctx.config, usage)
    if text_only and outcome.fallback_reason:
        record.update(fallback_used=True, fallback_reason=outcome.fallback_reason)
        fallback = (Route(IMAGE_TEXT, "fallback after text-only validation failed") if route.kind == TEXT
                    else Route(IMAGE, "fallback after structured-OCR validation failed"))
        record["inputs"] = _inputs(fallback, p.prepared_rel, p.page.get("text_file"), p.image_bytes, p.text)
        outcome = _call(ctx.extractor, fallback, p.text, p.image_bytes, p.mime, ctx.config, usage)
        route = fallback
    record["usage"] = usage.to_dict(ctx.settings)
    record["timing_seconds"]["gemini"] = round(time.perf_counter() - started, 2)
    record["warnings"] += outcome.warnings
    if outcome.error:
        record.update(status="failed", error={"code": "invalid_response", "message": outcome.error})
    else:
        _finish(record, outcome.data, method or f"gemini_{route.kind}")


def _run_local_ocr(ctx: _PageContext, record: dict, p: _PageInputs) -> tuple[dict, dict]:
    """PP-StructureV3 on the prepared image (cached in ocr/page_NN.json), then conversion."""
    from .local_ocr import engine_fingerprint  # no Paddle import: metadata only

    n = record["page_number"]
    ocr_dir = ctx.doc_dir / "ocr"
    cache_file = ocr_dir / f"page_{n:02d}.json"
    key = _sha(json.dumps({"engine": engine_fingerprint(), "image": _sha(p.image_bytes)}, sort_keys=True).encode())
    reduced, reused, seconds = None, False, None
    if cache_file.is_file() and not ctx.force:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("cache_key") == key:
                reduced, reused, seconds = cached["result"], True, cached["result"].get("seconds")
        except (json.JSONDecodeError, KeyError):
            reduced = None
    if reduced is None:
        reduced = ctx.local_ocr.analyse(ctx.doc_dir / p.prepared_rel)
        seconds = reduced.get("seconds")
        ocr_dir.mkdir(exist_ok=True)
        _write_json(cache_file, {"cache_key": key, "image": p.prepared_rel, "image_sha256": _sha(p.image_bytes),
                                 "engine": getattr(ctx.local_ocr, "settings", None), "result": reduced})
    with Image.open(ctx.doc_dir / p.prepared_rel) as img:
        gray = np.asarray(img.convert("L"))
    data, stats = ocr_convert.convert(reduced, gray, ctx.config, native_text=p.native_text)
    record["local_ocr"] = {"cache_file": f"ocr/{cache_file.name}", "cache_key": key, "reused_from_cache": reused,
                           "ocr_seconds": seconds, "image": p.prepared_rel, "stats": stats}
    record["timing_seconds"]["local_ocr"] = 0.0 if reused else seconds
    return data, stats


def _local_page(ctx: _PageContext, record: dict, p: _PageInputs) -> None:
    record.update(route=LOCAL_OCR, route_reason=f"local mode ({record['route_reason']})")
    record["inputs"] = {"image": p.prepared_rel, "image_sha256": _sha(p.image_bytes), "text": None, "text_role": None}
    if ctx.dry_run:
        record["status"] = "planned"
        return
    data, stats = _run_local_ocr(ctx, record, p)
    if stats["review_cells"]:
        record["warnings"].append(f"{stats['review_cells']}_cells_need_review")
    _finish(record, data, ocr_convert.EXTRACTION_METHOD)


def _hybrid_page(ctx: _PageContext, record: dict, p: _PageInputs, route: Route) -> None:
    # Digital page whose own text keeps the layout: the existing native-text route.
    if route.kind == TEXT:
        record["hybrid_decision"] = {"kind": "native_text", "reason": route.reason}
        _gemini_page(ctx, record, p, route)
        return
    local, stats = _run_local_ocr(ctx, record, p)
    decision = hybrid.decide(stats, ctx.config)
    record["hybrid_decision"] = {"kind": decision.kind, "reason": decision.reason}
    if decision.kind == hybrid.ACCEPT_LOCAL:
        record.update(route=LOCAL_OCR, route_reason=decision.reason)
        record["inputs"] = {"image": p.prepared_rel, "image_sha256": _sha(p.image_bytes), "text": None,
                            "text_role": None}
        if ctx.dry_run:
            record["status"] = "planned"
            return
        _finish(record, local, ocr_convert.EXTRACTION_METHOD)
        return
    if decision.kind == hybrid.OCR_STRUCTURED:
        gemini_route = Route(hybrid.OCR_STRUCTURED, decision.reason)
        source = hybrid.structured_text(local)
    else:  # the existing image route for this page type (image / image+text / image+ocr_hint)
        gemini_route = route if route.uses_image else Route(IMAGE, decision.reason)
        source = None
    record.update(route=gemini_route.kind, route_reason=decision.reason)
    _gemini_page(ctx, record, p, gemini_route, source_text=source,
                 method=f"hybrid_gemini_{gemini_route.kind}")
    if record["status"] == "completed" and record.get("cache_source") != "same_mode":
        disagreements = hybrid.attach_ocr_provenance(record["data"], local)
        if disagreements:
            record["warnings"].append(f"{disagreements}_figures_differ_from_local_ocr")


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
    uses_text = route.uses_text or route.kind == hybrid.OCR_STRUCTURED
    result = extractor.extract(build_prompt(route.kind, text if uses_text else None),
                               image if route.uses_image else None, mime)
    usage.add(route.kind, result)
    checked = validate_response(result.text, route.kind,
                                text if route.kind in (TEXT, hybrid.OCR_STRUCTURED) else None, config)
    warnings = list(checked.warnings)
    if result.finish_reason and result.finish_reason not in ("STOP", "FinishReason.STOP"):
        warnings.append(f"finish_reason_{result.finish_reason.lower()}")
    return _Outcome(checked.data, warnings, checked.fallback_reason, checked.error)


def _document_summary(manifest: dict, records: list[dict], processed: set[int], settings: GeminiSettings,
                      model_info: dict | None, dry_run: bool, mode: str = "gemini") -> dict:
    tables, notes, issues, companies, periods, cells = [], [], [], {}, {}, []
    totals = Usage()
    local_seconds = 0.0
    for r in records:
        if r.get("usage") and not r.get("reused_from_cache") and r["page_number"] in processed:
            u = r["usage"]
            totals.api_calls += u["api_calls"]
            totals.retries += u["retries"]
            totals.input_tokens += u["input_tokens"]
            totals.output_tokens += u["output_tokens"]
            totals.thinking_tokens += u["thinking_tokens"]
        if r["page_number"] in processed:
            local_seconds += ((r.get("timing_seconds") or {}).get("local_ocr") or 0.0)
        data = r.get("data")
        if not data:
            continue
        n, image = r["page_number"], r["inputs"].get("image") or r["orientation"]["prepared_image"]
        for i, table in enumerate(data["tables"]):
            tables.append({"page_number": n, "table_index": i, "source_image": image, **table})
            headers = {c["column_index"]: c for c in table["columns"]}
            for ri, row in enumerate(table["rows"]):
                for c in row["cells"]:
                    col = headers.get(c["column_index"], {})
                    cells.append({
                        "page_number": n, "table_index": i, "table_title": table.get("title"),
                        "row_index": ri, "row_label": row["label"], "note_ref": row.get("note_ref"),
                        "row_type": row.get("row_type"), "column_index": c["column_index"],
                        "column_header": col.get("header"), "period": col.get("period"),
                        "raw_text": c["raw_text"], "status": c["status"], "value": c.get("value"),
                        "needs_review": c.get("needs_review", False), "confidence": c.get("confidence"),
                        "bbox": c.get("bbox"), "source_image": image,
                        "extraction_method": table.get("extraction_method") or r.get("extraction_method"),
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
        "mode": mode,
        "document_id": manifest["document_id"],
        "source_file": manifest["source_file"],
        "file_hash": manifest["file_hash"],
        "model": settings.model if mode != "local" else None,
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
            "this_run": {**{k: v for k, v in totals.to_dict(settings).items() if k != "calls"},
                         "local_ocr_seconds": round(local_seconds, 1)},
            "cells_needing_review": sum(1 for c in cells if c["needs_review"]),
        },
        "pages": [{
            "page_number": r["page_number"],
            "status": r["status"],
            "route": r["route"],
            "route_reason": r["route_reason"],
            "extraction_method": r.get("extraction_method"),
            "hybrid_decision": (r.get("hybrid_decision") or {}).get("kind"),
            "fallback_used": r["fallback_used"],
            "reused_from_cache": r["reused_from_cache"],
            "orientation_detected": (r.get("orientation") or {}).get("detected_angle"),
            "orientation_correction": (r.get("orientation") or {}).get("correction_applied"),
            "prepared_image": (r.get("orientation") or {}).get("prepared_image"),
            "statement_type": (r.get("data") or {}).get("statement_type"),
            "estimated_cost_usd": (r.get("usage") or {}).get("estimated_cost_usd"),
            "warnings": r["warnings"],
            "error": r["error"],
            "timing_seconds": r.get("timing_seconds"),
            "extraction_file": f"{output_dir_name(mode)}/page_{r['page_number']:02d}.json",
        } for r in records],
        "companies": [{"name": k, "pages": v} for k, v in companies.items()],
        "reporting_periods": [{"period": k, "pages": v} for k, v in periods.items()],
        "tables": tables,
        "notes": notes,
        "issues": issues,
        # One row per table cell, flat and ready to load into a spreadsheet.
        "cells": cells,
    }
