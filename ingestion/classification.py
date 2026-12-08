"""Page classification based on the inspection result.

The rules deliberately look at *how much* of the page images cover rather than
whether images exist at all, so logos, signatures and stamps on digital pages do
not turn them into "scanned" pages.
"""

from __future__ import annotations

from enum import Enum

from .config import PipelineConfig
from .inspection import PageInspection


class PageType(str, Enum):
    DIGITAL = "digital"            # native text, images (if any) are decorative
    SCANNED = "scanned"            # image-dominated, no text layer
    SCANNED_OCR = "scanned_ocr"    # image-dominated with a hidden (OCR) text layer
    MIXED = "mixed"                # native visible text combined with substantial images


def classify_page(page: PageInspection, config: PipelineConfig) -> tuple[PageType, str]:
    """Return the page type and a short human-readable reason (stored in the manifest)."""
    has_text = page.text_chars >= config.min_text_chars
    coverage = page.image_coverage

    if coverage >= config.full_page_image_coverage:
        if not has_text:
            return PageType.SCANNED, f"images cover {coverage:.0%} of the page and there is no text layer"
        if page.hidden_text_ratio >= config.ocr_hidden_text_ratio:
            return PageType.SCANNED_OCR, (
                f"images cover {coverage:.0%} of the page and {page.hidden_text_ratio:.0%} "
                "of the text is invisible or hidden beneath the image (OCR layer)"
            )
        return PageType.MIXED, (
            f"images cover {coverage:.0%} of the page and visible native text is drawn on top"
        )

    if has_text:
        if coverage >= config.mixed_image_coverage:
            return PageType.MIXED, f"native text plus images covering {coverage:.0%} of the page"
        return PageType.DIGITAL, f"native text; images cover {coverage:.0%} of the page"

    if coverage >= config.mixed_image_coverage:
        return PageType.SCANNED, (
            f"no text layer; images cover {coverage:.0%} of the page (partial-page scan)"
        )
    return PageType.DIGITAL, "no text layer and no significant images (vector-only or blank page)"
