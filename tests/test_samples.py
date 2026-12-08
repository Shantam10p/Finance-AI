"""Acceptance criteria 1-4, 7 and 9 on the real benchmark documents.

Each sample is checked against an independent reader (pypdf) rather than the
pipeline's own PDF library, so the tests do not just confirm themselves.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter
from pypdf import PdfReader

from conftest import SAMPLES
from ingestion import process_document

BENCHMARKS = {
    "audited_financials_2081_82.pdf": 20,  # the 20-page benchmark named in the requirements
    "audit_report_81_82.pdf": 18,          # second sample: Flate-wrapped JPEGs with side margins
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module", params=sorted(BENCHMARKS))
def processed(request, tmp_path_factory):
    source = SAMPLES / request.param
    if not source.exists():
        pytest.skip(f"benchmark sample not present: {source}")
    hash_before = _sha(source)
    out = tmp_path_factory.mktemp("out")
    manifest = process_document(source, out, document_id="doc")
    return {
        "source": source,
        "expected_pages": BENCHMARKS[request.param],
        "hash_before": hash_before,
        "manifest": manifest,
        "root": out / "doc",
    }


def test_exact_page_image_count(processed):
    root, n = processed["root"], processed["expected_pages"]
    images = sorted((root / "images").iterdir())
    assert len(images) == n
    assert processed["manifest"]["total_pages"] == n
    assert processed["manifest"]["status"] == "completed"


def test_original_numbering_preserved(processed):
    n = processed["expected_pages"]
    pages = processed["manifest"]["pages"]
    assert [p["page_number"] for p in pages] == list(range(1, n + 1))
    assert [p["image_file"] for p in pages] == [f"images/page_{i:02d}.jpg" for i in range(1, n + 1)]


def test_all_pages_classified_scanned(processed):
    # Verified independently: every page has no text layer and one full-page image.
    reader = PdfReader(processed["source"])
    for page, record in zip(reader.pages, processed["manifest"]["pages"]):
        assert not (page.extract_text() or "").strip()
        assert len(page.images) == 1
        assert record["page_type"] == "scanned"
        assert record["has_text"] is False and record["text_file"] is None
    assert not (processed["root"] / "text").exists()


def test_images_are_original_jpeg_bytes(processed):
    """Criterion 2: stored images are the embedded JPEG streams, unmodified."""
    reader = PdfReader(processed["source"])
    for page, record in zip(reader.pages, processed["manifest"]["pages"]):
        stored = (processed["root"] / record["image_file"]).read_bytes()
        assert stored == page.images[0].data
        assert record["original_bytes_preserved"] and record["image_source"] == "embedded"
        assert record["extraction"]["embedded_verification"]["passed"]


def test_manifest_metadata_accurate(processed):
    reader = PdfReader(processed["source"])
    manifest = processed["manifest"]
    assert manifest["file_hash"] == processed["hash_before"]
    assert manifest["file_size"] == processed["source"].stat().st_size
    for page, record in zip(reader.pages, manifest["pages"]):
        with Image.open(processed["root"] / record["image_file"]) as img:
            assert img.size == (record["width"], record["height"])
            img.load()
        assert record["pdf_rotation"] == int(page.get("/Rotate", 0)) == record["rotation_applied"]
        # estimated DPI = pixels / (placed width in points / 72); the placement comes from
        # the page's content stream, e.g. "561.333 0 0 842 16.8333 0 cm".
        placed_w = record["image_bbox_pt"][2] - record["image_bbox_pt"][0]
        assert record["estimated_dpi"] == pytest.approx(min(
            record["width"] / (placed_w / 72),
            record["height"] / (float(page.mediabox.height) / 72),
        ), abs=0.2)
        expected_warning = "very_low_resolution" if record["estimated_dpi"] < 100 else "low_resolution"
        assert expected_warning in record["warnings"]
        for key in ("blur_score", "brightness", "contrast", "dynamic_range"):
            assert isinstance(record["quality"][key], float)
    on_disk = json.loads((processed["root"] / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(manifest))


def test_original_pdf_unchanged(processed):
    """Criterion 9: the source file is untouched and original.pdf is an exact copy."""
    assert _sha(processed["source"]) == processed["hash_before"]
    assert _sha(processed["root"] / "original.pdf") == processed["hash_before"]


def test_embedded_image_matches_full_render(processed):
    """The stored JPEG placed on a white page matches PDFium's render of that page."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(processed["source"])
    try:
        for index, record in enumerate(processed["manifest"]["pages"]):
            page = pdf[index]
            scale = 100 / 72  # a different resolution from the pipeline's own 50-DPI check
            rendered = page.render(scale=scale).to_pil().convert("L")
            canvas = Image.new("L", rendered.size, 255)
            left, bottom, right, top = record["image_bbox_pt"]
            stored = Image.open(io.BytesIO((processed["root"] / record["image_file"]).read_bytes())).convert("L")
            box = (round(left * scale), round((page.get_height() - top) * scale))
            canvas.paste(stored.resize((round((right - left) * scale), round((top - bottom) * scale)),
                                       Image.Resampling.BOX), box)
            # Light blur so resampling differences along text edges do not dominate.
            blur = ImageFilter.GaussianBlur(1.5)
            diff = np.abs(np.asarray(canvas.filter(blur), np.float32) - np.asarray(rendered.filter(blur), np.float32))
            assert diff.mean() < 4, f"page {index + 1}: mean diff {diff.mean():.2f}"
            assert (diff > 64).mean() < 0.001, f"page {index + 1}: localised differences"
            page.close()
    finally:
        pdf.close()
