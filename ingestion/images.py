"""Page image production: keep the original embedded scan when it faithfully
represents the page, otherwise render the full page with PDFium.
"""

from __future__ import annotations

import io
import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter

from .classification import PageType
from .config import PipelineConfig
from .inspection import ImageInfo, PageInspection

logger = logging.getLogger(__name__)

# PIL transpose operations that rotate an image clockwise by the PDF /Rotate angle.
_CLOCKWISE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


@dataclass
class PageImage:
    """The image produced for one page, ready to be written to disk."""

    image: Image.Image                      # decoded pixels, exactly as stored on disk
    extension: str                          # "jpg" or "png"
    source: str                             # "embedded" or "rendered"
    estimated_dpi: float
    rotation_applied: int
    original_bytes: bytes | None = None     # original JPEG stream, written unchanged when set
    render_dpi: float | None = None
    image_bbox_pt: tuple[float, float, float, float] | None = None  # page region the image covers
    notes: list[str] = field(default_factory=list)          # warnings to surface in the manifest
    details: dict = field(default_factory=dict)             # extraction details for the manifest

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    def encoded(self) -> bytes:
        if self.original_bytes is not None:
            return self.original_bytes
        buffer = io.BytesIO()
        dpi = round(self.estimated_dpi) or 72
        self.image.save(buffer, format="PNG", dpi=(dpi, dpi))
        return buffer.getvalue()


# --------------------------------------------------------------------------- decisions

def embedded_image_candidate(
    page: PageInspection, config: PipelineConfig
) -> tuple[ImageInfo | None, str | None]:
    """Return the single image that represents the whole page, or the reason there is none."""
    if not page.images:
        return None, "no_images"
    if len(page.images) > 1:
        return None, "multiple_images"
    image = page.images[0]
    if image.page_coverage < config.full_page_image_coverage:
        return None, "image_does_not_cover_page"
    crop, tolerance = page.crop_box, 1.0  # points
    if (image.bbox[0] < crop[0] - tolerance or image.bbox[1] < crop[1] - tolerance
            or image.bbox[2] > crop[2] + tolerance or image.bbox[3] > crop[3] + tolerance):
        return None, "image_extends_beyond_visible_page"
    if page.visible_text_chars > 0:
        return None, "visible_text_over_image"
    if page.path_objects or page.shading_objects:
        return None, "vector_graphics_present"
    if not image.is_upright:
        return None, "image_rotated_or_skewed_on_page"
    pixel_aspect = image.pixel_width / image.pixel_height
    placed_aspect = (image.bbox[2] - image.bbox[0]) / (image.bbox[3] - image.bbox[1])
    if abs(pixel_aspect / placed_aspect - 1) > config.aspect_ratio_tolerance:
        return None, "image_stretched_on_page"
    return image, None


def choose_render_dpi(page: PageInspection, page_type: PageType, config: PipelineConfig) -> float:
    """Pick the resolution for rendering a page without discarding or inventing detail.

    Digital pages use the configured DPI. Scanned pages use the scan's native DPI
    (never upscaled). Mixed pages use whichever is higher, so neither the vector
    text nor the scan loses detail.
    """
    native = page.max_image_dpi
    if page_type is PageType.DIGITAL or native is None:
        return float(config.render_dpi)
    native = math.ceil(native)
    if page_type in (PageType.SCANNED, PageType.SCANNED_OCR):
        return float(min(native, config.max_render_dpi))
    return float(min(max(config.render_dpi, native), config.max_render_dpi))


# --------------------------------------------------------------------------- operations

def render_page(page: pdfium.PdfPage, dpi: float) -> Image.Image:
    """Render the complete page (annotations and form fields included, /Rotate applied)."""
    bitmap = page.render(scale=dpi / 72, draw_annots=True, may_draw_forms=True)
    try:
        return bitmap.to_pil().convert("RGB")  # convert() copies out of the PDFium buffer
    finally:
        bitmap.close()


def _decode_embedded(image: ImageInfo) -> tuple[Image.Image, bytes | None, list[str]]:
    """Decode the embedded image. Returns (pixels, original JPEG bytes if reusable, notes)."""
    notes: list[str] = []
    if image.is_jpeg:
        data = image.handle.get_data(decode_simple=True)  # strips wrappers such as FlateDecode
        pil = Image.open(io.BytesIO(data))
        pil.load()
        exif_orientation = pil.getexif().get(0x0112, 1)
        if pil.size != (image.pixel_width, image.pixel_height):
            notes.append("jpeg_size_mismatch")
        elif pil.mode not in ("L", "RGB"):
            notes.append(f"jpeg_colour_mode_{pil.mode.lower()}")
        elif exif_orientation not in (None, 1):
            notes.append("jpeg_exif_orientation_present")
        else:
            return pil, data, notes
    bitmap = image.handle.get_bitmap(render=False)
    try:
        pil = bitmap.to_pil().convert("RGB")
    finally:
        bitmap.close()
    return pil, None, notes


def _verify_against_render(
    page: pdfium.PdfPage, inspection: PageInspection, image: ImageInfo,
    pixels: Image.Image, config: PipelineConfig,
) -> dict:
    """Compare the embedded image (placed on a white page) with a low-resolution render."""
    scale = config.verify_render_dpi / 72
    rendered = render_page(page, config.verify_render_dpi).convert("L")

    crop = inspection.crop_box
    canvas_w = max(1, round((crop[2] - crop[0]) * scale))
    canvas_h = max(1, round((crop[3] - crop[1]) * scale))
    canvas = Image.new("L", (canvas_w, canvas_h), 255)
    left = round((image.bbox[0] - crop[0]) * scale)
    top = round((crop[3] - image.bbox[3]) * scale)
    width = max(1, round((image.bbox[2] - image.bbox[0]) * scale))
    height = max(1, round((image.bbox[3] - image.bbox[1]) * scale))
    canvas.paste(pixels.convert("L").resize((width, height), Image.Resampling.BOX), (left, top))
    if inspection.rotation in _CLOCKWISE:
        canvas = canvas.transpose(_CLOCKWISE[inspection.rotation])
    if canvas.size != rendered.size:
        canvas = canvas.resize(rendered.size, Image.Resampling.BOX)

    blur = ImageFilter.GaussianBlur(config.verify_blur_radius)
    canvas, rendered = canvas.filter(blur), rendered.filter(blur)
    diff = np.abs(np.asarray(canvas, dtype=np.int16) - np.asarray(rendered, dtype=np.int16))
    mean_diff = float(diff.mean())
    outliers = float((diff > config.verify_outlier_level).mean())
    return {
        "mean_abs_diff": round(mean_diff, 3),
        "outlier_fraction": round(outliers, 5),
        "passed": mean_diff <= config.verify_max_mean_diff and outliers <= config.verify_max_outlier_fraction,
    }


def produce_page_image(
    page: pdfium.PdfPage, inspection: PageInspection, page_type: PageType, config: PipelineConfig
) -> PageImage:
    """Produce the stored page image according to the page classification."""
    notes: list[str] = []
    details: dict = {}

    if page_type in (PageType.SCANNED, PageType.SCANNED_OCR):
        candidate, reason = embedded_image_candidate(inspection, config)
        if candidate is None:
            details["render_reason"] = reason
        else:
            result = _try_embedded(page, inspection, candidate, config, details)
            if result is not None:
                return result
            notes.append("embedded_image_rejected")

    dpi = choose_render_dpi(inspection, page_type, config)
    pixels = render_page(page, dpi)
    scan_dpi = inspection.max_image_dpi
    has_scan = scan_dpi is not None and inspection.image_coverage >= config.mixed_image_coverage
    estimated = min(dpi, scan_dpi) if has_scan else dpi
    return PageImage(
        image=pixels,
        extension="png",
        source="rendered",
        estimated_dpi=estimated,
        render_dpi=dpi,
        rotation_applied=inspection.rotation,  # PDFium applies /Rotate while rendering
        image_bbox_pt=inspection.crop_box,
        notes=notes,
        details=details,
    )


def _try_embedded(
    page: pdfium.PdfPage, inspection: PageInspection, image: ImageInfo,
    config: PipelineConfig, details: dict,
) -> PageImage | None:
    try:
        pixels, jpeg_bytes, decode_notes = _decode_embedded(image)
    except Exception as exc:  # noqa: BLE001 - any decoder failure means "render instead"
        logger.warning("Page %d: embedded image could not be decoded (%s); rendering instead",
                       inspection.page_number, exc)
        details["render_reason"] = "embedded_image_decode_failed"
        return None

    if config.verify_embedded:
        verification = _verify_against_render(page, inspection, image, pixels, config)
        details["embedded_verification"] = verification
        if not verification["passed"]:
            logger.warning("Page %d: embedded image does not match the rendered page %s; rendering instead",
                           inspection.page_number, verification)
            details["render_reason"] = "embedded_image_differs_from_page"
            return None

    rotation = inspection.rotation
    if rotation in _CLOCKWISE:
        # Rotating decoded pixels by a multiple of 90 degrees is exact; the result is
        # stored losslessly as PNG instead of re-encoding the JPEG.
        pixels = pixels.transpose(_CLOCKWISE[rotation])
        jpeg_bytes = None

    return PageImage(
        image=pixels,
        extension="jpg" if jpeg_bytes is not None else "png",
        source="embedded",
        estimated_dpi=image.effective_dpi,
        rotation_applied=rotation,
        original_bytes=jpeg_bytes,
        image_bbox_pt=image.bbox,
        notes=decode_notes,
        details=details,
    )

