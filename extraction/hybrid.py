"""Hybrid mode: deterministic decisions taken after local OCR (no LLM involved).

Per page (see pipeline._hybrid_page):
  1. blank                                   -> skip
  2. digital page whose text layer keeps the table layout
                                             -> Gemini on the native text (existing text route)
  3. otherwise run local OCR, then :func:`decide`:
     a. no table and few figures, OCR confident  -> accept the local result (narrative page)
     b. tables reconstructed cleanly             -> Gemini on the structured OCR text (no image)
     c. anything doubtful                        -> Gemini on the prepared image (existing route)

High OCR confidence is never taken as proof on its own: (b) still requires every figure
to parse cleanly, no cell flagged for review, consistent table structure and, on digital
pages, agreement with the PDF text layer. Gemini's figures are then checked back against
the OCR figures (:func:`attach_ocr_provenance`); any disagreement is flagged for review.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import ExtractionConfig
from .validation import amount_key

ACCEPT_LOCAL = "local_ocr"
OCR_STRUCTURED = "ocr_structured"
GEMINI_IMAGE = "image"


@dataclass(frozen=True)
class Decision:
    kind: str
    reason: str


def decide(stats: dict, config: ExtractionConfig) -> Decision:
    outside = stats["amounts_outside_tables"]
    if stats["tables"] == 0:
        conf = stats.get("mean_ocr_confidence") or 0.0
        if outside <= config.hybrid_narrative_max_amounts and conf >= config.hybrid_narrative_min_confidence:
            return Decision(ACCEPT_LOCAL, f"no table, {outside} figures, mean OCR confidence {conf:.2f}")
        if stats.get("ocr_lines", 0) == 0:
            return Decision(GEMINI_IMAGE, "local OCR found no text")
        return Decision(GEMINI_IMAGE, f"no table detected but {outside} figures / confidence {conf:.2f}")

    problems = []
    if outside > config.hybrid_narrative_max_amounts:
        problems.append(f"{outside} figures outside detected tables")
    min_conf = stats.get("min_numeric_confidence")
    if min_conf is not None and min_conf < config.hybrid_min_numeric_confidence:
        problems.append(f"lowest figure confidence {min_conf:.2f}")
    if stats.get("numeric_without_confidence"):
        problems.append(f"{stats['numeric_without_confidence']} figures without an OCR confidence")
    if stats["review_cells"] > config.hybrid_max_review_cells:
        problems.append(f"{stats['review_cells']} cells flagged for review")
    consistent = stats["rows_consistent"] / stats["rows_total"] if stats["rows_total"] else 0.0
    if consistent < config.hybrid_min_consistent_rows:
        problems.append(f"only {consistent:.0%} of table rows have the full column count")
    if stats["text_layer_mismatches"] > 0:
        problems.append(f"{stats['text_layer_mismatches']} figures disagree with the text layer")
    if stats["numeric_cells"] == 0:
        problems.append("tables contain no figures")
    if problems:
        return Decision(GEMINI_IMAGE, "; ".join(problems))
    return Decision(OCR_STRUCTURED, f"{stats['tables']} tables, {stats['numeric_cells']} figures, "
                                    f"all clean (min confidence {min_conf:.2f})")


def _show(cell: dict) -> str:
    if cell["status"] == "dash":
        return cell["raw_text"] or "-"
    if cell["status"] in ("unreadable", "ambiguous"):
        return f"[{cell['status']}: {cell['raw_text']}]"
    return cell["raw_text"].replace("|", "/")


def structured_text(local: dict) -> str:
    """Render the local OCR result for Gemini: tables as pipe tables, then text blocks."""
    parts = []
    for i, t in enumerate(local["tables"]):
        has_notes = any(r["note_ref"] for r in t["rows"])
        head = ["(row label)"] + (["Notes"] if has_notes else []) + [c["header"] or f"(column {c['column_index']})"
                                                                     for c in t["columns"]]
        lines = [f"[Table {i + 1}] printed title: {t['title'] or '(none detected)'}",
                 "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for r in t["rows"]:
            row = [r["label"].replace("|", "/")] + ([r["note_ref"] or ""] if has_notes else [])
            lines.append("| " + " | ".join(row + [_show(c) for c in r["cells"]]) + " |")
        parts.append("\n".join(lines))
    for n in local["notes"]:
        parts.append(f"[Text] {n['title'] + chr(10) if n['title'] else ''}{n['text']}")
    return "\n\n".join(parts)


def attach_ocr_provenance(data: dict, local: dict) -> int:
    """Give Gemini's figures the local OCR's coordinates and confidence, matching on the exact
    printed digits. Figures the local OCR did not read identically are flagged for review.
    Returns the number of disagreements."""
    pool: dict[str, list[dict]] = {}
    for t in local["tables"]:
        for r in t["rows"]:
            for c in r["cells"]:
                if c["status"] in ("number", "zero"):
                    pool.setdefault(amount_key(c["raw_text"]), []).append(c)
    disagreements = 0
    for ti, t in enumerate(data["tables"]):
        for r in t["rows"]:
            for c in r["cells"]:
                if c["status"] not in ("number", "zero"):
                    continue
                matches = pool.get(amount_key(c["raw_text"]))
                if matches:
                    src = matches.pop(0)
                    c.update(bbox=src["bbox"], confidence=src["confidence"],
                             needs_review=c.get("needs_review", False) or src["needs_review"])
                else:
                    disagreements += 1
                    c["needs_review"] = True
                    data["issues"].append({"location": f"table {ti} row '{r['label']}' column {c['column_index']}",
                                           "raw_text": c["raw_text"],
                                           "issue": "local OCR did not read this figure identically"})
    return disagreements
