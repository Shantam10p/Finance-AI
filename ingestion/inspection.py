"""Page inspection: geometry, rotation, text availability and image placement.

Everything here is read-only. The result (:class:`PageInspection`) is a plain
description of the page that classification, extraction and the manifest use.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Iterator

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

logger = logging.getLogger(__name__)

# A 2-D affine transform in PDF order: (a, b, c, d, e, f) maps (x, y) to
# (a*x + c*y + e, b*x + d*y + f).
Matrix = tuple[float, float, float, float, float, float]
BBox = tuple[float, float, float, float]  # (left, bottom, right, top) in PDF points

IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_COVERAGE_GRID = 256  # resolution of the occupancy grid used to compute image coverage
_INVISIBLE_RENDER_MODES = {pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE, pdfium_c.FPDF_TEXTRENDERMODE_CLIP}


@dataclass
class ImageInfo:
    """One image drawn on the page."""

    index: int                      # z-order position among all drawn objects
    pixel_width: int
    pixel_height: int
    bbox: BBox                      # placement on the page (unrotated PDF coordinates)
    matrix: Matrix                  # full image-space -> page-space transform
    filters: list[str]
    nested: bool                    # drawn from inside a Form XObject
    dpi_x: float
    dpi_y: float
    page_coverage: float            # share of the visible page area this image covers
    handle: pdfium.PdfImage = field(repr=False, compare=False)

    @property
    def effective_dpi(self) -> float:
        return min(self.dpi_x, self.dpi_y)

    @property
    def is_upright(self) -> bool:
        """True when the image is drawn unrotated, unflipped and unskewed."""
        a, b, c, d, _, _ = self.matrix
        scale = max(abs(a), abs(d), 1e-9)
        return a > 0 and d > 0 and abs(b) / scale < 1e-3 and abs(c) / scale < 1e-3

    @property
    def is_jpeg(self) -> bool:
        complex_filters = [f for f in self.filters if f not in pdfium.PdfImage.SIMPLE_FILTERS]
        return complex_filters == ["DCTDecode"]

    def summary(self) -> dict:
        return {
            "pixel_width": self.pixel_width,
            "pixel_height": self.pixel_height,
            "bbox": [round(v, 2) for v in self.bbox],
            "filters": self.filters,
            "dpi": [round(self.dpi_x, 1), round(self.dpi_y, 1)],
            "page_coverage": round(self.page_coverage, 4),
            "upright": self.is_upright,
            "nested_in_form": self.nested,
        }


@dataclass
class PageInspection:
    page_number: int                # 1-based, as in the source PDF
    crop_box: BBox
    width_pt: float                 # displayed size (after /Rotate)
    height_pt: float
    rotation: int                   # /Rotate value, clockwise degrees
    text_chars: int                 # non-whitespace characters in the text layer
    visible_text_chars: int         # chars drawn visibly and not hidden under an image
    hidden_text_chars: int          # chars with invisible render mode or hidden beneath an image
    images: list[ImageInfo]
    image_coverage: float           # union of all image areas / visible page area
    path_objects: int
    shading_objects: int
    form_objects: int
    annotations: int

    @property
    def has_text(self) -> bool:
        return self.text_chars > 0

    @property
    def hidden_text_ratio(self) -> float:
        total = self.visible_text_chars + self.hidden_text_chars
        return self.hidden_text_chars / total if total else 0.0

    @property
    def largest_image(self) -> ImageInfo | None:
        return max(self.images, key=lambda im: im.page_coverage, default=None)

    @property
    def max_image_dpi(self) -> float | None:
        dpis = [im.effective_dpi for im in self.images if im.page_coverage > 0.05]
        return max(dpis) if dpis else None

    def summary(self) -> dict:
        return {
            "crop_box": [round(v, 2) for v in self.crop_box],
            "width_pt": round(self.width_pt, 2),
            "height_pt": round(self.height_pt, 2),
            "text_chars": self.text_chars,
            "visible_text_chars": self.visible_text_chars,
            "hidden_text_chars": self.hidden_text_chars,
            "image_count": len(self.images),
            "image_coverage": round(self.image_coverage, 4),
            "path_objects": self.path_objects,
            "shading_objects": self.shading_objects,
            "form_objects": self.form_objects,
            "annotations": self.annotations,
            "images": [im.summary() for im in self.images],
        }


# --------------------------------------------------------------------------- helpers

def _compose(inner: Matrix, outer: Matrix) -> Matrix:
    """Transform that applies ``inner`` first, then ``outer``."""
    a1, b1, c1, d1, e1, f1 = inner
    a2, b2, c2, d2, e2, f2 = outer
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _transform_bbox(bbox: BBox, m: Matrix) -> BBox:
    left, bottom, right, top = bbox
    points = [_apply(m, x, y) for x in (left, right) for y in (bottom, top)]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _matrix_of(obj: pdfium.PdfObject) -> Matrix:
    m = obj.get_matrix()
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def _intersect(a: BBox, b: BBox) -> BBox | None:
    left, bottom = max(a[0], b[0]), max(a[1], b[1])
    right, top = min(a[2], b[2]), min(a[3], b[3])
    return (left, bottom, right, top) if right > left and top > bottom else None


def _area(b: BBox) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _contains(outer: BBox, inner: BBox, tolerance: float = 2.0) -> bool:
    return (
        inner[0] >= outer[0] - tolerance and inner[1] >= outer[1] - tolerance
        and inner[2] <= outer[2] + tolerance and inner[3] <= outer[3] + tolerance
    )


def _union_coverage(boxes: list[BBox], page: BBox) -> float:
    """Share of the page covered by the union of boxes (rasterised on a coarse grid)."""
    if not boxes:
        return 0.0
    width, height = page[2] - page[0], page[3] - page[1]
    if width <= 0 or height <= 0:
        return 0.0
    grid = np.zeros((_COVERAGE_GRID, _COVERAGE_GRID), dtype=bool)
    for box in boxes:
        clipped = _intersect(box, page)
        if clipped is None:
            continue
        x0 = int(math.floor((clipped[0] - page[0]) / width * _COVERAGE_GRID + 1e-6))
        x1 = int(math.ceil((clipped[2] - page[0]) / width * _COVERAGE_GRID - 1e-6))
        y0 = int(math.floor((clipped[1] - page[1]) / height * _COVERAGE_GRID + 1e-6))
        y1 = int(math.ceil((clipped[3] - page[1]) / height * _COVERAGE_GRID - 1e-6))
        grid[y0:y1, x0:x1] = True
    return float(grid.mean())


def _walk(page: pdfium.PdfPage, textpage: pdfium.PdfTextPage,
          form: pdfium.PdfObject | None = None, ctm: Matrix = IDENTITY,
          level: int = 0, max_depth: int = 15) -> Iterator[tuple[pdfium.PdfObject, Matrix, int]]:
    """Yield (object, parent-to-page transform, nesting level) in drawing order."""
    kwargs = {"form": form, "level": level} if form is not None else {}
    for obj in page.get_objects(max_depth=1, textpage=textpage, **kwargs):
        yield obj, ctm, level
        if obj.type == pdfium_c.FPDF_PAGEOBJ_FORM and level < max_depth:
            yield from _walk(page, textpage, obj, _compose(_matrix_of(obj), ctm), level + 1, max_depth)


def _text_length(obj: pdfium.PdfTextObj) -> int:
    try:
        return sum(1 for ch in obj.extract() if not ch.isspace())
    except pdfium.PdfiumError:
        return 0


# --------------------------------------------------------------------------- main entry

def inspect_page(page: pdfium.PdfPage, page_number: int) -> PageInspection:
    crop_box: BBox = tuple(page.get_cropbox())  # type: ignore[assignment]
    visible_box = _intersect(crop_box, tuple(page.get_mediabox())) or crop_box  # type: ignore[arg-type]
    page_area = _area(visible_box)
    width_pt, height_pt = page.get_size()
    rotation = page.get_rotation()

    textpage = page.get_textpage()
    try:
        full_text = textpage.get_text_bounded()
        text_chars = sum(1 for ch in full_text if not ch.isspace())

        images: list[ImageInfo] = []
        texts: list[tuple[int, BBox, int, bool]] = []  # (z-index, bbox, chars, invisible)
        paths = shadings = forms = 0

        for index, (obj, ctm, level) in enumerate(_walk(page, textpage)):
            if obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                matrix = _compose(_matrix_of(obj), ctm)
                bbox = _transform_bbox((0.0, 0.0, 1.0, 1.0), matrix)
                px_w, px_h = obj.get_px_size()
                a, b, c, d, _, _ = matrix
                span_x, span_y = math.hypot(a, b), math.hypot(c, d)
                visible = _intersect(bbox, visible_box)
                images.append(ImageInfo(
                    index=index,
                    pixel_width=px_w,
                    pixel_height=px_h,
                    bbox=bbox,
                    matrix=matrix,
                    filters=list(obj.get_filters()),
                    nested=level > 0,
                    dpi_x=px_w / (span_x / 72) if span_x else 0.0,
                    dpi_y=px_h / (span_y / 72) if span_y else 0.0,
                    page_coverage=_area(visible) / page_area if visible and page_area else 0.0,
                    handle=obj,
                ))
            elif obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
                mode = pdfium_c.FPDFTextObj_GetTextRenderMode(obj)
                bbox = _transform_bbox(obj.get_bounds(), ctm)
                texts.append((index, bbox, _text_length(obj), mode in _INVISIBLE_RENDER_MODES))
            elif obj.type == pdfium_c.FPDF_PAGEOBJ_PATH:
                paths += 1
            elif obj.type == pdfium_c.FPDF_PAGEOBJ_SHADING:
                shadings += 1
            elif obj.type == pdfium_c.FPDF_PAGEOBJ_FORM:
                forms += 1
    finally:
        textpage.close()

    # Text counts as hidden if its render mode is invisible (typical OCR layer) or
    # if an image drawn later covers it completely ("text under image" OCR output).
    visible_chars = hidden_chars = 0
    for z, bbox, chars, invisible in texts:
        covered = any(im.index > z and _contains(im.bbox, bbox) for im in images)
        if invisible or covered:
            hidden_chars += chars
        else:
            visible_chars += chars

    inspection = PageInspection(
        page_number=page_number,
        crop_box=crop_box,
        width_pt=width_pt,
        height_pt=height_pt,
        rotation=rotation,
        text_chars=text_chars,
        visible_text_chars=visible_chars,
        hidden_text_chars=hidden_chars,
        images=images,
        image_coverage=_union_coverage([im.bbox for im in images], visible_box),
        path_objects=paths,
        shading_objects=shadings,
        form_objects=forms,
        annotations=pdfium_c.FPDFPage_GetAnnotCount(page),
    )
    logger.debug("Page %d inspected: %s", page_number, inspection.summary())
    return inspection
