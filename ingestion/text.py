"""Native text-layer extraction (no OCR)."""

from __future__ import annotations

import pypdfium2 as pdfium


def extract_text(page: pdfium.PdfPage) -> str:
    """Return the page's text layer in reading order as produced by PDFium.

    Line endings are normalised to ``\\n``. Returns an empty string when the page
    has no extractable text.
    """
    textpage = page.get_textpage()
    try:
        text = textpage.get_text_bounded()
    finally:
        textpage.close()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text if text.strip() else ""
