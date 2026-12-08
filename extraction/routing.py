"""Deterministic routing: what to send to Gemini for each page (no LLM involved)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .config import ExtractionConfig
from .validation import text_preserves_table_layout

# Route kinds
SKIP = "skip"
IMAGE = "image"
TEXT = "text"
IMAGE_TEXT = "image+text"
IMAGE_OCR = "image+ocr_hint"


@dataclass(frozen=True)
class Route:
    kind: str
    reason: str

    @property
    def uses_image(self) -> bool:
        return self.kind in (IMAGE, IMAGE_TEXT, IMAGE_OCR)

    @property
    def uses_text(self) -> bool:
        return self.kind in (TEXT, IMAGE_TEXT, IMAGE_OCR)


def ink_fraction(image: Image.Image) -> float:
    """Share of pixels clearly darker than the paper (robust to off-white scans)."""
    grey = image.convert("L")
    grey.thumbnail((800, 800))
    arr = np.asarray(grey, dtype=np.int16)
    paper = np.percentile(arr, 90)
    return float((arr < paper - 90).mean())


def route_page(page: dict, text: str, ink: float, config: ExtractionConfig) -> Route:
    """Choose the extraction route from Phase 1 metadata, the text layer and the image."""
    page_type = page["page_type"]
    chars = len("".join(text.split()))

    if chars == 0 and ink < config.blank_max_ink_fraction:
        return Route(SKIP, f"blank page (no text, {ink:.3%} ink)")

    if page_type == "digital":
        if chars == 0:
            return Route(IMAGE, "digital page without a text layer; content is visual")
        if chars < config.min_text_chars_for_text_route:
            inspection = page.get("inspection") or {}
            if inspection.get("path_objects", 0) or inspection.get("image_coverage", 0) >= 0.05:
                return Route(IMAGE, f"little text ({chars} chars) plus graphics; content is mostly visual")
            return Route(TEXT, f"short text-only page ({chars} chars)")
        ok, why = text_preserves_table_layout(text, config)
        return Route(TEXT, f"text layer reliable: {why}") if ok else Route(IMAGE_TEXT, f"text layer loses structure: {why}")

    if page_type == "scanned":
        return Route(IMAGE, "scanned page")

    if page_type == "scanned_ocr":
        if chars >= config.ocr_text_min_chars:
            return Route(IMAGE_OCR, f"scan with OCR layer ({chars} chars) sent as an unreliable hint")
        return Route(IMAGE, f"scan; OCR layer too short to help ({chars} chars)")

    if page_type == "mixed":
        return Route(IMAGE_TEXT if chars else IMAGE, "mixed page: image plus available text")

    return Route(IMAGE, f"unknown page type '{page_type}'; sending image")
