"""Pipeline orchestration: validate -> inspect -> classify -> extract -> assess -> manifest."""

from __future__ import annotations

import logging
import re
import shutil
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

from .classification import PageType, classify_page
from .config import PipelineConfig
from .errors import DocumentValidationError, IngestionError, OutputExistsError
from .images import produce_page_image
from .inspection import inspect_page
from .manifest import new_manifest, write_manifest
from .quality import measure_quality, quality_warnings
from .text import extract_text
from .validation import read_input_file, sha256_bytes, sha256_file, validate_pdf_bytes

logger = logging.getLogger(__name__)


def default_document_id(source: Path, file_hash: str) -> str:
    """Readable, content-addressed id: '<file stem>_<first 8 hex chars of sha256>'."""
    stem = re.sub(r"[^A-Za-z0-9]+", "_", source.stem).strip("_").lower()[:60] or "document"
    return f"{stem}_{file_hash[:8]}"


def _prepare_output_dir(path: Path, overwrite: bool) -> None:
    if path.exists():
        if not overwrite:
            raise OutputExistsError(
                f"Output folder already exists: {path}. Use --overwrite to replace it."
            )
        if not (path / "manifest.json").is_file():
            raise OutputExistsError(
                f"Refusing to overwrite {path}: it was not created by this pipeline (no manifest.json)."
            )
        shutil.rmtree(path)
    (path / "images").mkdir(parents=True)


def process_document(
    input_path: str | Path,
    output_root: str | Path,
    config: PipelineConfig | None = None,
    document_id: str | None = None,
    overwrite: bool = False,
) -> dict:
    """Process one PDF and return its manifest (also written to ``manifest.json``).

    Raises :class:`DocumentValidationError` when the file cannot be processed at all
    (a manifest with ``status: failed`` is still written once an output folder exists)
    and :class:`OutputExistsError` when the output folder already exists.
    Individual page failures do not stop the document; they are recorded per page.
    """
    config = config or PipelineConfig()
    source = Path(input_path)
    data = read_input_file(source)  # raises for missing / unreadable / empty files
    file_hash = sha256_bytes(data)
    document_id = document_id or default_document_id(source, file_hash)
    out_dir = Path(output_root) / document_id
    _prepare_output_dir(out_dir, overwrite)

    manifest = new_manifest(document_id, source, config)
    manifest.update(file_hash=file_hash, file_size=len(data))
    manifest_path = out_dir / "manifest.json"

    # Preserve the customer's file byte-for-byte (written from the hashed bytes).
    if b"%PDF-" in data[:1024]:
        original = out_dir / "original.pdf"
        original.write_bytes(data)
        if sha256_file(original) != file_hash:
            raise IngestionError(f"Copy of the original PDF is not identical: {original}", "copy_mismatch")
        manifest["original_file"] = "original.pdf"

    try:
        document = validate_pdf_bytes(data, source)
    except DocumentValidationError as exc:
        manifest.update(status="failed", error=exc.to_dict())
        write_manifest(manifest, manifest_path)
        raise

    try:
        manifest.update(total_pages=document.total_pages, pdf_version=document.pdf_version)
        manifest["warnings"].extend(document.warnings)
        digits = max(2, len(str(document.total_pages)))
        for index in range(document.total_pages):
            record = _process_page(document.pdf, index, out_dir, digits, config)
            manifest["pages"].append(record)
            logger.info("Page %d: %s -> %s (%s)", record["page_number"], record["page_type"],
                        record["image_file"], record["status"])
    finally:
        document.close()

    failed = [p for p in manifest["pages"] if p["status"] != "completed"]
    if not failed:
        manifest["status"] = "completed"
    elif len(failed) < len(manifest["pages"]):
        manifest["status"] = "completed_with_errors"
    else:
        manifest["status"] = "failed"
        manifest["error"] = {"code": "all_pages_failed", "message": "No page could be processed."}
    manifest["page_type_counts"] = dict(Counter(p["page_type"] for p in manifest["pages"] if p["page_type"]))
    write_manifest(manifest, manifest_path)
    logger.info("Document %s: %s (%d pages)", document_id, manifest["status"], len(manifest["pages"]))
    return manifest


def _process_page(pdf: pdfium.PdfDocument, index: int, out_dir: Path, digits: int,
                  config: PipelineConfig) -> dict:
    page_number = index + 1  # original numbering is always preserved
    record: dict = {
        "page_number": page_number,
        "page_type": None,
        "classification_reason": None,
        "image_file": None,
        "image_source": None,
        "image_format": None,
        "original_bytes_preserved": False,
        "width": None,
        "height": None,
        "image_bbox_pt": None,
        "estimated_dpi": None,
        "render_dpi": None,
        "has_text": False,
        "text_source": None,
        "text_reliability": None,
        "text_file": None,
        "text_char_count": 0,
        "pdf_rotation": None,
        "rotation_applied": None,
        "quality": None,
        "warnings": [],
        "inspection": None,
        "extraction": None,
        "status": "processing",
        "error": None,
    }
    page = None
    try:
        page = pdf[index]
        inspection = inspect_page(page, page_number)
        page_type, reason = classify_page(inspection, config)
        record.update(
            page_type=page_type.value,
            classification_reason=reason,
            pdf_rotation=inspection.rotation,
            inspection=inspection.summary(),
        )

        page_image = produce_page_image(page, inspection, page_type, config)
        image_name = f"page_{page_number:0{digits}d}.{page_image.extension}"
        (out_dir / "images" / image_name).write_bytes(page_image.encoded())
        metrics = measure_quality(page_image.image)
        # Metrics are recorded for every image, but scan-quality warnings only make sense
        # for pages carrying scanned content; a vector render of a digital page is exact.
        warnings = list(page_image.notes)
        if page_type is not PageType.DIGITAL:
            warnings += quality_warnings(metrics, page_image.estimated_dpi, config)
        record.update(
            image_file=f"images/{image_name}",
            image_source=page_image.source,
            image_format=page_image.extension,
            original_bytes_preserved=page_image.original_bytes is not None,
            width=page_image.width,
            height=page_image.height,
            image_bbox_pt=[round(v, 2) for v in page_image.image_bbox_pt] if page_image.image_bbox_pt else None,
            estimated_dpi=round(page_image.estimated_dpi, 1),
            render_dpi=page_image.render_dpi,
            rotation_applied=page_image.rotation_applied,
            quality=metrics.to_dict(),
            extraction=page_image.details,
        )

        text = extract_text(page) if inspection.has_text else ""
        if text:
            text_dir = out_dir / "text"
            text_dir.mkdir(exist_ok=True)
            text_name = f"page_{page_number:0{digits}d}.txt"
            (text_dir / text_name).write_text(text, encoding="utf-8")
            is_ocr = page_type is PageType.SCANNED_OCR
            record.update(
                has_text=True,
                text_source="ocr_layer" if is_ocr else "native",
                text_reliability="low" if is_ocr else "high",
                text_file=f"text/{text_name}",
                text_char_count=sum(1 for ch in text if not ch.isspace()),
            )
            if is_ocr:
                warnings.append("ocr_text_unreliable")
        elif page_type is PageType.DIGITAL:
            warnings.append("no_text_layer")

        record["warnings"] = sorted(set(warnings))
        record["status"] = "completed"
    except Exception as exc:  # noqa: BLE001 - one bad page must not stop the document
        logger.exception("Page %d failed", page_number)
        record.update(status="failed", error={"code": type(exc).__name__, "message": str(exc)})
    finally:
        if page is not None:
            page.close()
    return record
