"""Classification and extraction on synthetic PDFs covering each page type and edge case."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

import fixtures as fx
from ingestion import PipelineConfig, process_document
from ingestion.quality import measure_quality, quality_warnings


def _run(pdf: Path, out_dir: Path, doc_id: str = "doc") -> tuple[dict, Path]:
    manifest = process_document(pdf, out_dir, document_id=doc_id)
    return manifest, out_dir / doc_id


def _similarity(a: Image.Image, b: Image.Image) -> float:
    """Mean absolute grey difference after bringing both to the same small size."""
    size = (300, 424)
    a = np.asarray(a.convert("L").resize(size, Image.Resampling.BOX), dtype=np.float32)
    b = np.asarray(b.convert("L").resize(size, Image.Resampling.BOX), dtype=np.float32)
    return float(np.abs(a - b).mean())


# Acceptance criterion 5: a digitally generated PDF produces page images and extracted text.
def test_digital_pdf(tmp_path, out_dir, logo_jpeg):
    manifest, root = _run(fx.digital_pdf(tmp_path / "digital.pdf", logo_jpeg), out_dir)
    assert manifest["status"] == "completed"
    assert [p["page_number"] for p in manifest["pages"]] == [1, 2]
    for page in manifest["pages"]:
        assert page["page_type"] == "digital"  # the logo must not make it "scanned" or "mixed"
        assert page["image_source"] == "rendered" and page["image_format"] == "png"
        assert page["render_dpi"] == 200
        assert (page["width"], page["height"]) == (1654, 2339)  # A4 at 200 DPI
        assert page["text_source"] == "native" and page["text_reliability"] == "high"
        with Image.open(root / page["image_file"]) as img:
            assert img.format == "PNG" and img.size == (page["width"], page["height"])
    text = (root / manifest["pages"][0]["text_file"]).read_text(encoding="utf-8")
    assert "Statement of Profit or Loss" in text and "2,703,279.39" in text


def test_custom_render_dpi(tmp_path, out_dir, logo_jpeg):
    pdf = fx.digital_pdf(tmp_path / "digital.pdf", logo_jpeg)
    manifest = process_document(pdf, out_dir, PipelineConfig(render_dpi=100), document_id="d")
    assert manifest["pages"][0]["width"] == 827


def test_scanned_ocr_invisible_text(tmp_path, out_dir, scan_jpeg):
    manifest, root = _run(fx.scanned_ocr_pdf(tmp_path / "ocr.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned_ocr"
    assert page["image_source"] == "embedded" and page["original_bytes_preserved"]
    assert page["text_source"] == "ocr_layer" and page["text_reliability"] == "low"
    assert "ocr_text_unreliable" in page["warnings"]
    assert "Line item 01" in (root / page["text_file"]).read_text(encoding="utf-8")
    # The stored JPEG is the original file, byte for byte.
    assert (root / page["image_file"]).read_bytes() == scan_jpeg.read_bytes()


def test_scanned_ocr_text_hidden_under_image(tmp_path, out_dir, scan_jpeg):
    manifest, _ = _run(fx.scanned_ocr_pdf(tmp_path / "ocr2.pdf", scan_jpeg, text_under_image=True), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned_ocr"
    assert page["image_source"] == "embedded"


# Acceptance criterion 8: multiple-image pages are handled without losing visible content.
def test_scan_split_into_strips(tmp_path, out_dir, scan_jpeg):
    manifest, root = _run(fx.split_scan_pdf(tmp_path / "split.pdf", scan_jpeg, tmp_path), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned"
    assert page["inspection"]["image_count"] == 2
    assert page["inspection"]["image_coverage"] > 0.99
    assert page["image_source"] == "rendered"
    assert page["extraction"]["render_reason"] == "multiple_images"
    # Rendered at the scan's native resolution (150 DPI), not upscaled to 200.
    assert page["render_dpi"] == 150
    with Image.open(root / page["image_file"]) as rendered, Image.open(scan_jpeg) as source:
        assert _similarity(rendered, source) < 3.0  # both halves present


def test_mixed_page(tmp_path, out_dir, scan_jpeg):
    manifest, root = _run(fx.mixed_pdf(tmp_path / "mixed.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "mixed"
    assert page["image_source"] == "rendered"
    assert page["text_source"] == "native"
    assert "Management commentary" in (root / page["text_file"]).read_text(encoding="utf-8")


def test_pdf_rotation_applied_to_embedded_scan(tmp_path, out_dir, scan_jpeg):
    manifest, root = _run(fx.rotated_scan_pdf(tmp_path / "rot.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["pdf_rotation"] == 90 and page["rotation_applied"] == 90
    assert page["image_source"] == "embedded" and page["image_format"] == "png"
    assert not page["original_bytes_preserved"]  # rotated losslessly, stored as PNG
    with Image.open(root / page["image_file"]) as stored, Image.open(scan_jpeg) as source:
        assert stored.size == (source.height, source.width)
        expected = source.transpose(Image.Transpose.ROTATE_270)  # 90 degrees clockwise
        assert np.array_equal(np.asarray(stored.convert("RGB")), np.asarray(expected.convert("RGB")))
    assert page["extraction"]["embedded_verification"]["passed"]


def test_scan_larger_than_crop_box_is_rendered(tmp_path, out_dir, scan_jpeg):
    """Storing the full embedded scan would expose content the page itself hides."""
    manifest, root = _run(fx.cropped_scan_pdf(tmp_path / "cropped.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned"
    assert page["image_source"] == "rendered"
    assert page["extraction"]["render_reason"] == "image_extends_beyond_visible_page"
    assert page["image_bbox_pt"] == [40.0, 40.0, round(fx.PAGE_W - 40, 2), round(fx.PAGE_H - 40, 2)]
    with Image.open(root / page["image_file"]) as img:  # 150 DPI scan -> crop box at 150 DPI
        expected = ((fx.PAGE_W - 80) * 150 / 72, (fx.PAGE_H - 80) * 150 / 72)
        assert all(abs(got - want) <= 1 for got, want in zip(img.size, expected))  # PDFium rounding


def test_vector_overlay_forces_render(tmp_path, out_dir, scan_jpeg):
    manifest, _ = _run(fx.scan_with_vector_overlay_pdf(tmp_path / "overlay.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned"
    assert page["image_source"] == "rendered"
    assert page["extraction"]["render_reason"] == "vector_graphics_present"


def test_verification_rejects_mismatching_embedded_image(tmp_path, out_dir, scan_jpeg):
    """With the structural check bypassed, the render comparison alone must catch the overlay."""
    import ingestion.images as images

    pdf = fx.scan_with_vector_overlay_pdf(tmp_path / "overlay.pdf", scan_jpeg)
    original = images.embedded_image_candidate
    images.embedded_image_candidate = lambda page, config: (page.images[0], None)
    try:
        manifest, _ = _run(pdf, out_dir)
    finally:
        images.embedded_image_candidate = original
    page = manifest["pages"][0]
    assert page["image_source"] == "rendered"
    assert page["extraction"]["render_reason"] == "embedded_image_differs_from_page"
    assert not page["extraction"]["embedded_verification"]["passed"]


def test_image_inside_form_xobject(tmp_path, out_dir, scan_jpeg):
    manifest, root = _run(fx.nested_form_scan_pdf(tmp_path / "form.pdf", scan_jpeg), out_dir)
    page = manifest["pages"][0]
    assert page["page_type"] == "scanned"
    assert page["inspection"]["images"][0]["nested_in_form"]
    assert page["inspection"]["image_coverage"] > 0.99
    assert page["image_source"] == "embedded"
    assert (root / page["image_file"]).read_bytes() == scan_jpeg.read_bytes()


def test_quality_warnings_flag_blur_and_faint_scans(scan_jpeg):
    config = PipelineConfig()
    sharp = Image.open(scan_jpeg)
    assert "possible_blur" not in quality_warnings(measure_quality(sharp), 150, config)
    blurred = sharp.filter(ImageFilter.GaussianBlur(4))
    assert "possible_blur" in quality_warnings(measure_quality(blurred), 150, config)
    faint = Image.eval(sharp.convert("L"), lambda v: 170 + v * 70 // 255)
    assert "low_contrast" in quality_warnings(measure_quality(faint), 150, config)
    assert "very_low_resolution" in quality_warnings(measure_quality(sharp), 77, config)
