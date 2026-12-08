"""Extraction instructions. Any change here must bump PROMPT_VERSION (it is part of the cache key)."""

from __future__ import annotations

import hashlib

PROMPT_VERSION = "1.1"  # 1.1: added the structured-OCR route (hybrid mode)

BASE_INSTRUCTIONS = """\
You are transcribing one page of a company's financial statements (often audited statements
from Nepal, which may use Nepali dates such as "32 Ashad 2082" and Devanagari text).

Return JSON that matches the provided schema. Rules:
1. Transcribe only what is printed on this page. Never infer, calculate, convert, round or
   correct any figure, label, date or name. If something is not on the page, use null or an
   empty list.
2. raw_text must reproduce each figure exactly as printed, including thousands separators
   (e.g. 1,23,456.78), parentheses, minus signs, currency symbols and footnote marks.
3. Cell status:
   - number: a printed non-zero amount; zero: printed 0 or 0.00; dash: a printed "-" or dash;
   - blank: the cell exists but nothing is printed; text: non-numeric words;
   - unreadable: something is printed but you cannot read it (put your best partial reading
     in raw_text, or "" if none, and add an issue);
   - ambiguous: readable but you are unsure of a character (add an issue);
   - missing: the value should exist but is cut off or not visible on the page.
4. Keep labels, headings and terminology exactly as printed. Do not translate or rename.
5. Columns: list every value column in left-to-right order. Every row has exactly one cell
   per column, matched by column_index, so that figures stay under the correct heading and
   period. Join stacked header lines with " | ".
6. Mark subtotal and total rows. Record note references in note_ref.
7. Put narrative accounting notes in notes (verbatim). Do not repeat table figures there.
8. List every unreadable, ambiguous, cut-off or inconsistent item in issues.
9. Set content_complete to false if any financial content could not be captured fully.
"""

IMAGE_ONLY = "The page image is attached. It is the only source."

TEXT_ONLY = """\
The page comes from a digitally generated PDF. Its embedded text layer is below; it is
authoritative for characters and figures. Line breaks approximate the layout.

--- PAGE TEXT ---
{text}
--- END PAGE TEXT ---"""

IMAGE_AND_NATIVE_TEXT = """\
The page image is attached, together with the page's embedded (digital) text layer below.
Use the text for exact characters and figures and the image for table structure,
column alignment and anything the text layer does not contain.

--- PAGE TEXT ---
{text}
--- END PAGE TEXT ---"""

IMAGE_AND_OCR_HINT = """\
The page image is attached and is authoritative. Below is an OCR text layer that was already
in the PDF. It may contain recognition errors: use it only as a hint and always follow the
image where they differ.

--- OCR TEXT (UNRELIABLE) ---
{text}
--- END OCR TEXT ---"""

OCR_STRUCTURED = """The page is a scan that a local OCR and table-structure engine has already read. Its output
is below: tables as reconstructed by the engine (cells in their detected rows and columns),
then the remaining text blocks. No image is attached.
- Copy every figure exactly as shown; do not change any character of a figure.
- Keep each figure in the row and column where the engine placed it.
- "[unreadable: ...]" or "[ambiguous: ...]" cells must keep that status (add an issue).
- Your task is to supply the structure the engine cannot: statement type, titles, row types,
  column periods, currency and unit, company name, and notes, using only what is printed.

--- OCR OUTPUT ---
{text}
--- END OCR OUTPUT ---"""


def build_prompt(route_kind: str, text: str | None) -> str:
    templates = {
        "image": IMAGE_ONLY,
        "text": TEXT_ONLY,
        "image+text": IMAGE_AND_NATIVE_TEXT,
        "image+ocr_hint": IMAGE_AND_OCR_HINT,
        "ocr_structured": OCR_STRUCTURED,
    }
    return BASE_INSTRUCTIONS + "\n" + templates[route_kind].format(text=text or "")


def prompt_fingerprint() -> str:
    material = PROMPT_VERSION + BASE_INSTRUCTIONS + IMAGE_ONLY + TEXT_ONLY + IMAGE_AND_NATIVE_TEXT + IMAGE_AND_OCR_HINT + OCR_STRUCTURED
    return hashlib.sha256(material.encode()).hexdigest()[:16]
