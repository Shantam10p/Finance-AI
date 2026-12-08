"""Deterministic checks on Gemini's output: schema validation, figure parsing and,
for text-only extraction, completeness against the page's own text layer."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from .config import ExtractionConfig
from .schema import CellStatus, PageExtraction

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_CURRENCY = re.compile(r"(?i)\b(?:rs|npr|nrs|inr|usd)\.?|[₹$€£]")
# Financial amounts: thousands separators (incl. 1,23,456 grouping), or 2 decimals,
# or 3+ digits. Bare 4-digit years (1900-2100) are excluded.
_AMOUNT = re.compile(r"\(?-?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?\)?|\(?-?\d+\.\d{2}\)?|\(?-?\d{3,}\)?")


def normalise_digits(text: str) -> str:
    return text.translate(_DEVANAGARI_DIGITS)


def parse_amount(raw: str) -> Decimal | None:
    """Parse a printed figure exactly as written. Returns None if it is not a plain number.

    Handles 1,234.56 / 1,23,456.78 grouping, (1,234) and -1,234 / 1,234- negatives,
    currency markers, trailing % and Devanagari digits. Never guesses.
    """
    s = _CURRENCY.sub("", normalise_digits(raw)).strip().replace(" ", "")
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s.startswith("-"):
        negative, s = True, s[1:]
    elif s.endswith("-") and len(s) > 1:
        negative, s = True, s[:-1]
    s = s.rstrip("%")
    if not re.fullmatch(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?", s):
        return None
    try:
        value = Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None
    return -value if negative else value


def amount_key(raw: str) -> str:
    """Canonical digits-only form used to match a figure between text and extraction."""
    return re.sub(r"[^0-9.]", "", normalise_digits(raw)).strip(".")


def find_amounts(text: str) -> list[str]:
    tokens = _AMOUNT.findall(normalise_digits(text))
    return [t for t in tokens if not (re.fullmatch(r"\d{4}", t) and 1900 <= int(t) <= 2100)]


def text_preserves_table_layout(text: str, config: ExtractionConfig) -> tuple[bool, str]:
    """Decide whether a digital page's text layer keeps rows and columns intact."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    numeric = [(ln, find_amounts(ln)) for ln in lines]
    numeric = [(ln, amts) for ln, amts in numeric if amts]
    total = sum(len(a) for _, a in numeric)
    if total < config.narrative_max_amounts:
        return True, f"narrative text with {total} figures"
    orphans = sum(1 for ln, _ in numeric if len(re.findall(r"[A-Za-zऀ-ॿ]", ln)) < 2)
    if orphans / len(numeric) > config.table_orphan_number_ratio:
        return False, f"{orphans}/{len(numeric)} figure lines have no label (columns split from rows)"
    counts = Counter(len(a) for _, a in numeric)
    share = counts.most_common(1)[0][1] / len(numeric)
    if share < config.table_min_consistent_ratio:
        return False, f"inconsistent figures per row ({share:.0%} share the usual column count)"
    return True, f"{len(numeric)} table rows keep labels and a consistent column count"


@dataclass
class ValidationResult:
    extraction: PageExtraction | None
    data: dict | None                      # extraction with parsed values added
    warnings: list[str] = field(default_factory=list)
    fallback_reason: str | None = None     # set when a text-only result should be retried with the image
    error: str | None = None               # set when the response is unusable


def validate_response(raw_json: str | None, route_kind: str, source_text: str | None,
                      config: ExtractionConfig) -> ValidationResult:
    if not raw_json:
        return ValidationResult(None, None, error="empty_response", fallback_reason="empty_response")
    try:
        extraction = PageExtraction.model_validate_json(raw_json)
    except ValidationError as exc:
        return ValidationResult(None, None, error=f"schema_validation_failed: {exc.error_count()} errors",
                                fallback_reason="schema_validation_failed")

    warnings: list[str] = []
    data = extraction.model_dump(mode="json")
    extracted_amounts: list[str] = []
    for t_index, table in enumerate(data["tables"]):
        n_cols = len(table["columns"])
        for r_index, row in enumerate(table["rows"]):
            where = f"table {t_index} row {r_index}"
            if len(row["cells"]) != n_cols:
                warnings.append(f"{where}: {len(row['cells'])} cells for {n_cols} columns")
            for cell in row["cells"]:
                cell["value"] = None
                if not 0 <= cell["column_index"] < max(n_cols, 1):
                    warnings.append(f"{where}: column_index {cell['column_index']} out of range")
                if cell["status"] in (CellStatus.number.value, CellStatus.zero.value):
                    parsed = parse_amount(cell["raw_text"])
                    if parsed is None:
                        warnings.append(f"{where} column {cell['column_index']}: figure could not be parsed")
                        cell["status"] = CellStatus.ambiguous.value
                        continue
                    if (parsed == 0) != (cell["status"] == CellStatus.zero.value):
                        warnings.append(f"{where}: status '{cell['status']}' disagrees with printed value")
                    cell["value"] = float(parsed)
                    extracted_amounts.append(cell["raw_text"])

    result = ValidationResult(extraction, data, warnings)
    if not extraction.content_complete:
        result.warnings.append("model_reported_incomplete")

    # Text-only routes (native text, or structured OCR in hybrid mode): every figure must come
    # from the source text, and the source's figures must be covered.
    if route_kind in ("text", "ocr_structured") and source_text:
        source = {amount_key(a) for a in find_amounts(source_text)}
        got = {amount_key(a) for a in extracted_amounts if amount_key(a)}
        coverage = len(source & got) / len(source) if source else 1.0
        unmatched = len(got - source) / len(got) if got else 0.0
        if not extraction.content_complete:
            result.fallback_reason = "model_reported_incomplete"
        elif coverage < config.min_amount_coverage:
            result.fallback_reason = f"only {coverage:.0%} of the page's figures were extracted"
        elif unmatched > config.max_unmatched_amount_ratio:
            result.fallback_reason = f"{unmatched:.0%} of extracted figures are not in the page text"
    return result
