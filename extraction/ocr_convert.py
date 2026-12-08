"""Convert a reduced PP-StructureV3 result (local_ocr.reduce_result) into the common page
schema (schema.OutputPage). Pure, deterministic code: no Paddle, no model calls.

What it fills in:
  tables -> rows -> cells with raw_text exactly as OCR read it, a status, the parsed value,
  the cell's bbox and OCR confidence; column headers as printed; note references when the
  printed header says "Notes"; narrative text blocks as notes.

What it deliberately leaves unset (OCR cannot know it; nothing is guessed):
  statement_type, row_type, column period, currency, unit, company_name, reporting_periods,
  content_complete, continued_* flags.

Checks that flag a cell ``needs_review`` (and add an issue):
  - OCR confidence below ``ocr_review_confidence`` (a high score is still no proof);
  - digits that do not parse as a clean figure (e.g. "259.279,565.62");
  - a stray mark (".", "。") or ink in a cell OCR left empty that is not a clean dash;
  - a figure whose format differs from the rest of its column (e.g. "2" among "1,234.56");
  - on digital pages, a figure that does not appear in the PDF's own text layer.
Empty cells are checked in the image: a short horizontal stroke becomes ``dash``
(OCR engines routinely drop "-"), other ink becomes ``unreadable``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from statistics import mean

import numpy as np

from .config import ExtractionConfig
from .schema import CellStatus
from .validation import amount_key, find_amounts, parse_amount

EXTRACTION_METHOD = "paddleocr_ppstructurev3"
DASHES = {"-", "–", "—", "−", "‒", "--"}
_STRAY_MARK = re.compile(r"[\.\,。·•'`~_:;°=]+")
_NOTE_HEADER = re.compile(r"(?i)^\s*notes?\.?\s*(no\.?)?\s*$")
_TITLE_LABELS = {"paragraph_title", "doc_title", "table_title", "figure_title"}
_SKIP_LABELS = {"seal", "image", "header", "footer", "number", "header_image", "footer_image",
                "aside_text", "figure", "chart", "formula"}


# --------------------------------------------------------------------------- HTML table -> grid

class _TableHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[dict]] = []
        self._cell: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self._cell = {"text": "", "colspan": int(a.get("colspan") or 1), "rowspan": int(a.get("rowspan") or 1)}

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._cell["text"] = " ".join(self._cell["text"].split())
            self.rows[-1].append(self._cell)
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell["text"] += data


@dataclass
class GridCell:
    text: str
    bbox: list[float] | None
    spanned: bool = False      # covered by a neighbour's colspan/rowspan (text sits in the first cell)


def html_to_grid(html: str, cell_boxes: list | None) -> tuple[list[list[GridCell]], int]:
    """Parse table HTML into a rectangular grid. Cell boxes are assigned in <td> order when
    their count matches (PP-StructureV3 emits them in the same order)."""
    parser = _TableHTML()
    parser.feed(html)
    rows = [r for r in parser.rows if r]
    flat = [c for r in rows for c in r]
    boxes = cell_boxes if cell_boxes and len(cell_boxes) == len(flat) else None
    if boxes:
        for c, b in zip(flat, boxes):
            c["bbox"] = b
    width = max((sum(c["colspan"] for c in r) for r in rows), default=0)
    grid: list[list[GridCell | None]] = [[None] * width for _ in rows]
    for i, r in enumerate(rows):
        j = 0
        for c in r:
            while j < width and grid[i][j] is not None:
                j += 1
            if j >= width:
                break
            for di in range(c["rowspan"]):
                for dj in range(c["colspan"]):
                    if i + di < len(rows) and j + dj < width:
                        first = di == 0 and dj == 0
                        grid[i + di][j + dj] = GridCell(c["text"] if first else "", c.get("bbox"), not first)
            j += c["colspan"]
    filled = [[g or GridCell("", None) for g in row] for row in grid]
    _repair_boxes(filled)
    consistent = sum(1 for r in rows if len(r) == width and all(c["colspan"] == 1 for c in r))
    return filled, consistent


def _repair_boxes(grid: list[list[GridCell]]) -> None:
    """Replace degenerate cell boxes (the cell detector sometimes returns 2-px-high boxes) with
    one built from the row's and the column's well-formed boxes. Unrepairable ones become None."""
    boxes = [g.bbox for row in grid for g in row if g.bbox and not g.spanned]
    if not boxes:
        return
    med_h = float(np.median([b[3] - b[1] for b in boxes]))
    good = lambda b: b is not None and (b[3] - b[1]) >= 0.6 * med_h and (b[2] - b[0]) >= 6  # noqa: E731
    cols = len(grid[0]) if grid else 0
    col_x = []
    for j in range(cols):
        xs = [row[j].bbox for row in grid if good(row[j].bbox) and not row[j].spanned]
        col_x.append((float(np.median([b[0] for b in xs])), float(np.median([b[2] for b in xs]))) if xs else None)
    for row in grid:
        ys = [g.bbox for g in row if good(g.bbox)]
        row_y = (float(np.median([b[1] for b in ys])), float(np.median([b[3] for b in ys]))) if ys else None
        for j, g in enumerate(row):
            if g.bbox is not None and not good(g.bbox):
                g.bbox = ([round(col_x[j][0], 1), round(row_y[0], 1), round(col_x[j][1], 1), round(row_y[1], 1)]
                          if row_y and col_x[j] else None)


# --------------------------------------------------------------------------- cell checks

def classify_text(raw: str) -> CellStatus:
    s = raw.strip()
    if not s:
        return CellStatus.blank
    if s in DASHES:
        return CellStatus.dash
    value = parse_amount(s)
    if value is not None:
        return CellStatus.zero if value == 0 else CellStatus.number
    if _STRAY_MARK.fullmatch(s):
        return CellStatus.unreadable
    if re.search(r"\d", s) and not re.search(r"[A-Za-zऀ-ॿ]{2,}", s):
        return CellStatus.ambiguous  # digits that are not a clean figure
    return CellStatus.text


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """8-connected components of a small boolean mask: (y0, x0, y1, x1, pixel count)."""
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for y, x in zip(*np.nonzero(mask)):
        if seen[y, x]:
            continue
        stack, pts = [(y, x)], []
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            pts.append((cy, cx))
            for ny in (cy - 1, cy, cy + 1):
                for nx in (cx - 1, cx, cx + 1):
                    if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        ys, xs = zip(*pts)
        out.append((min(ys), min(xs), max(ys), max(xs), len(pts)))
    return out


def _long_runs(mask: np.ndarray, min_len: int) -> np.ndarray:
    """Pixels that belong to horizontal runs of at least ``min_len`` dark pixels."""
    out = np.zeros_like(mask)
    for i, row in enumerate(mask):
        if row.sum() < min_len:
            continue
        edges = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        for start, end in zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]):
            if end - start >= min_len:
                out[i, start:end] = True
    return out


def ink_in_cell(gray: np.ndarray, bbox: list[float], paper: float,
                core: tuple[float, float] | None = None) -> str:
    """Look at an empty-looking cell: 'blank', 'dash' (one short horizontal stroke) or 'ink'.

    ``core``: the row's text line (y0, y1) from OCR; only marks centred on it count, so
    fragments of neighbouring rows are ignored even when the cell box is misplaced.
    Ruling lines (long runs, also slightly skewed) and their fringe are removed first.
    """
    x0, y0, x1, y1 = (int(round(v)) for v in bbox)
    if core:
        y0, y1 = int(core[0] - 0.5 * (core[1] - core[0])), int(core[1] + 0.5 * (core[1] - core[0]))
    y0, x0 = max(0, y0 + 1), max(0, x0 + 2)
    crop = gray[y0:max(y0, y1 - 1), x0:max(x0, x1 - 2)]
    if crop.shape[0] < 6 or crop.shape[1] < 6:
        return "blank"
    h, w = crop.shape
    lo, hi = ((core[0] - y0) / h, (core[1] - y0) / h) if core else (0.2, 0.8)
    dark = crop < paper - 60
    rules = _long_runs(dark, max(12, int(0.25 * w))) | _long_runs(dark.T, max(8, int(0.6 * h))).T
    fringe = rules.copy()
    fringe[1:, :] |= rules[:-1, :]
    fringe[:-1, :] |= rules[1:, :]
    dark &= ~fringe
    line_h = (core[1] - core[0]) if core else h
    dashes, substantial = 0, 0
    for cy0, cx0, cy1, cx1, n in _components(dark):
        ch, cw = cy1 - cy0 + 1, cx1 - cx0 + 1
        if cw > 0.5 * w or ch > 0.7 * h:               # what is left of a rule
            continue
        if not lo <= (cy0 + cy1) / 2 / h <= hi:        # belongs to another row
            continue
        if not core and (cy0 == 0 or cy1 == h - 1):    # spills in from outside the cell
            continue
        if cw >= 3 and ch <= max(3, 0.35 * line_h) and cw >= 1.5 * ch and cw <= 0.5 * line_h + 8:
            dashes += 1
        elif n >= 15:                                  # could be a figure OCR missed
            substantial += 1
        # smaller specks (scan noise, comma tails from the row above) are ignored
    if substantial or dashes > 1:
        return "ink"
    return "dash" if dashes == 1 else "blank"


def _centre_in(box, cell) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return cell[0] <= cx <= cell[2] and cell[1] <= cy <= cell[3]


def _cell_confidence(text: str, cell_bbox, ocr: dict) -> float | None:
    """Lowest OCR score of the text lines inside the cell; without a cell box, of the lines
    whose text is exactly the cell's text."""
    if cell_bbox:
        scores = [s for b, s in zip(ocr.get("boxes", []), ocr.get("scores", [])) if b and _centre_in(b, cell_bbox)]
    else:
        scores = [s for t, s in zip(ocr.get("texts", []), ocr.get("scores", [])) if t.strip() == text.strip()]
    return round(min(scores), 4) if scores else None


def _label_band(label: GridCell, ocr: dict) -> tuple[float, float] | None:
    """Vertical extent of the row, from the OCR box of its label text. Cell boxes from the
    structure model can sit half a row off; the recognised text line cannot."""
    if not label.text or not label.bbox:
        return None
    cy = (label.bbox[1] + label.bbox[3]) / 2
    best = None
    for text, box in zip(ocr.get("texts", []), ocr.get("boxes", [])):
        if not box or not text.strip() or text.strip() not in label.text:
            continue
        if not label.bbox[0] - 5 <= (box[0] + box[2]) / 2 <= label.bbox[2] + 5:
            continue
        d = abs((box[1] + box[3]) / 2 - cy)
        if best is None or d < best[0]:
            best = (d, box)
    if best is None or best[0] > 2 * (label.bbox[3] - label.bbox[1]) + 10:
        return None
    return best[1][1], best[1][3]


def _union(boxes) -> list[float] | None:
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _decimals(raw: str) -> int:
    m = re.search(r"\.(\d+)\)?-?$", raw.strip())
    return len(m.group(1)) if m else 0


# --------------------------------------------------------------------------- conversion

@dataclass
class _Ctx:
    config: ExtractionConfig
    gray: np.ndarray | None
    paper: float
    text_layer_keys: set[str] | None
    issues: list[dict]
    stats: dict
    boxes_available: bool = False   # the current table came with cell boxes


def _flag(ctx: _Ctx, cell: dict, where: str, why: str) -> None:
    cell["needs_review"] = True
    ctx.issues.append({"location": where, "raw_text": cell["raw_text"] or None, "issue": why})


def _make_cell(ctx: _Ctx, g: GridCell, column_index: int, where: str, ocr: dict,
               band: tuple[float, float] | None = None) -> dict:
    status = classify_text(g.text)
    cell = {"column_index": column_index, "raw_text": g.text, "status": status.value, "value": None,
            "bbox": g.bbox, "confidence": _cell_confidence(g.text, g.bbox, ocr) if g.text else None,
            "needs_review": False}
    if g.spanned:
        return cell  # its text is in the merged cell's first position
    if status == CellStatus.blank and g.bbox is None and ctx.boxes_available:
        _flag(ctx, cell, where, "cell position unknown; could not confirm it is blank")
        return cell
    if status in (CellStatus.blank, CellStatus.unreadable) and g.bbox and ctx.gray is not None:
        seen = ink_in_cell(ctx.gray, g.bbox, ctx.paper, core=band)
        if seen == "dash":
            ctx.stats["dashes_from_pixels"] += 1
            cell["status"] = CellStatus.dash.value
            if g.text:  # OCR saw a stray mark where the image shows a dash
                _flag(ctx, cell, where, "OCR read a stray mark; the image shows a dash")
            return cell
        if seen == "ink" and status == CellStatus.blank:
            cell["status"] = CellStatus.unreadable.value
            _flag(ctx, cell, where, "OCR found no text but the cell contains ink")
            return cell
    if status == CellStatus.unreadable:
        _flag(ctx, cell, where, "stray mark, possibly a dash or speck")
    elif status == CellStatus.ambiguous:
        _flag(ctx, cell, where, "digits that do not form a clean figure")
    elif status in (CellStatus.number, CellStatus.zero):
        cell["value"] = float(parse_amount(g.text))
        conf = cell["confidence"]
        if conf is not None and conf < ctx.config.ocr_review_confidence:
            _flag(ctx, cell, where, f"low OCR confidence ({conf:.2f})")
        if ctx.text_layer_keys is not None and amount_key(g.text) not in ctx.text_layer_keys:
            ctx.stats["text_layer_mismatches"] += 1
            _flag(ctx, cell, where, "figure not found in the PDF text layer")
    return cell


def _column_format_check(ctx: _Ctx, table: dict, t_index: int) -> None:
    """Flag figures whose decimals differ from a clear majority of their column."""
    for col in table["columns"]:
        k = col["column_index"]
        cells = [(r, r["cells"][k]) for r in table["rows"]
                 if r["cells"][k]["status"] in ("number", "zero") and r["cells"][k]["raw_text"]]
        if len(cells) < 3:
            continue
        counts: dict[int, int] = {}
        for _, c in cells:
            counts[_decimals(c["raw_text"])] = counts.get(_decimals(c["raw_text"]), 0) + 1
        usual, n = max(counts.items(), key=lambda kv: kv[1])
        if n / len(cells) < 0.8:
            continue
        for row, c in cells:
            if _decimals(c["raw_text"]) != usual and not c["needs_review"]:
                ctx.stats["format_outliers"] += 1
                _flag(ctx, c, f"table {t_index} row '{row['label']}' column {k}",
                      f"format differs from the rest of the column ({usual} decimals expected)")


def _is_figure_row(cells: list[GridCell]) -> bool:
    return any(find_amounts(c.text) and parse_amount(c.text) is not None for c in cells)


def _is_header_row(cells: list[GridCell], label_col: int | None) -> bool:
    """Column headings: no figures, and at least two value cells with words or dates."""
    if _is_figure_row(cells):
        return False
    named = [g.text for j, g in enumerate(cells) if j != label_col and re.search(r"[A-Za-zऀ-ॿ]|\d+/\d+", g.text)]
    return len(named) >= 2 or (len(named) == 1 and sum(bool(g.text) for g in cells) == 2)


def _table_title(blocks: list[dict], table_bbox, used: set[int]) -> str | None:
    """A printed title directly above the table (layout label or a short text line)."""
    if not table_bbox:
        return None
    best = None
    for i, b in enumerate(blocks):
        if i in used or not b.get("bbox") or b["label"] == "table":
            continue
        gap = table_bbox[1] - b["bbox"][3]
        short = len(b["content"].strip()) <= 80 and "\n" not in b["content"].strip()
        if -5 <= gap <= 60 and (b["label"] in _TITLE_LABELS or (b["label"] == "text" and short)):
            if best is None or gap < best[0]:
                best = (gap, i)
    if best is None:
        return None
    used.add(best[1])
    return blocks[best[1]]["content"].strip()


def _convert_table(ctx: _Ctx, t_index: int, table: dict, title: str | None) -> dict | None:
    grid, consistent = html_to_grid(table["html"], table.get("cell_boxes"))
    if not grid or not grid[0]:
        return None
    ctx.boxes_available = ctx.gray is not None and any(g.bbox for row in grid for g in row)
    width = len(grid[0])
    ctx.stats["rows_total"] += len(grid)
    ctx.stats["rows_consistent"] += consistent

    # Label column: first column when it is mostly words.
    first = [g.text for g in (row[0] for row in grid) if g.text]
    label_col = 0 if first and sum(parse_amount(t) is None for t in first) / len(first) >= 0.5 else None
    # Header: the first row when it carries no figures and names at least two columns.
    header = grid[0] if _is_header_row(grid[0], label_col) else None
    body = grid[1:] if header else grid
    note_col = None
    if header:
        note_col = next((j for j, g in enumerate(header) if j != label_col and _NOTE_HEADER.match(g.text)), None)
    value_cols = [j for j in range(width) if j not in (label_col, note_col)]

    out = {"title": title, "statement_type": None, "currency": None, "unit": None,
           "columns": [{"column_index": k, "header": header[j].text if header else "", "period": None}
                       for k, j in enumerate(value_cols)],
           "rows": [], "continued_from_previous_page": None, "continues_on_next_page": None,
           "bbox": table.get("bbox"), "extraction_method": EXTRACTION_METHOD}
    for row in body:
        label = row[label_col].text if label_col is not None else ""
        where = f"table {t_index} row '{label}'"
        band = _label_band(row[label_col], table["ocr"]) if label_col is not None else None
        cells = [_make_cell(ctx, row[j], k, f"{where} column {k}", table["ocr"], band)
                 for k, j in enumerate(value_cols)]
        if not label and all(c["status"] == "blank" for c in cells) and not (note_col is not None and row[note_col].text):
            continue  # spacer row
        out["rows"].append({"label": label, "note_ref": (row[note_col].text or None) if note_col is not None else None,
                            "row_type": None, "cells": cells, "bbox": _union(g.bbox for g in row)})
    _column_format_check(ctx, out, t_index)
    return out


def convert(reduced: dict, gray: np.ndarray | None = None, config: ExtractionConfig | None = None,
            native_text: str | None = None) -> tuple[dict, dict]:
    """Return (page data in the common schema, statistics for routing and benchmarking).

    ``gray``: the prepared page as a greyscale array (enables the dash check).
    ``native_text``: the PDF's own text layer on digital pages (enables the figure cross-check).
    """
    config = config or ExtractionConfig()
    paper = float(np.percentile(gray, 90)) if gray is not None else 255.0
    keys = {amount_key(a) for a in find_amounts(native_text)} if native_text else None
    stats = {"tables": 0, "rows_total": 0, "rows_consistent": 0, "numeric_cells": 0,
             "min_numeric_confidence": None, "mean_numeric_confidence": None, "low_confidence_numeric": 0,
             "numeric_without_confidence": 0,
             "ambiguous_cells": 0, "unreadable_cells": 0, "dashes_from_pixels": 0, "format_outliers": 0,
             "text_layer_mismatches": 0, "amounts_outside_tables": 0, "review_cells": 0,
             "ocr_lines": len(reduced.get("ocr", {}).get("texts", [])),
             "mean_ocr_confidence": round(mean(reduced["ocr"]["scores"]), 4) if reduced.get("ocr", {}).get("scores") else None}
    ctx = _Ctx(config, gray, paper, keys, [], stats)

    blocks = reduced.get("blocks", [])
    used: set[int] = set()
    tables = []
    for i, t in enumerate(reduced.get("tables", [])):
        converted = _convert_table(ctx, len(tables), t, _table_title(blocks, t.get("bbox"), used))
        if converted:
            tables.append(converted)

    notes, current = [], None
    for i, b in enumerate(blocks):
        if i in used or b["label"] == "table" or b["label"] in _SKIP_LABELS or not b["content"].strip():
            continue
        text = b["content"].strip()
        stats["amounts_outside_tables"] += len(find_amounts(text))
        if b["label"] in _TITLE_LABELS:
            current = {"note_ref": None, "title": text, "text": ""}
            notes.append(current)
        else:
            if current is None:
                current = {"note_ref": None, "title": None, "text": ""}
                notes.append(current)
            current["text"] = (current["text"] + "\n\n" + text).strip()

    numeric = [c for t in tables for r in t["rows"] for c in r["cells"] if c["status"] in ("number", "zero")]
    confs = [c["confidence"] for c in numeric if c["confidence"] is not None]
    all_cells = [c for t in tables for r in t["rows"] for c in r["cells"]]
    stats.update(
        tables=len(tables), numeric_cells=len(numeric),
        min_numeric_confidence=min(confs) if confs else None,
        mean_numeric_confidence=round(mean(confs), 4) if confs else None,
        low_confidence_numeric=sum(1 for c in confs if c < config.ocr_review_confidence),
        numeric_without_confidence=len(numeric) - len(confs),
        ambiguous_cells=sum(1 for c in all_cells if c["status"] == "ambiguous"),
        unreadable_cells=sum(1 for c in all_cells if c["status"] == "unreadable"),
        review_cells=sum(1 for c in all_cells if c["needs_review"]),
    )
    data = {"statement_type": None, "statement_title": None, "company_name": None, "company_details": None,
            "reporting_periods": [], "currency": None, "unit": None, "tables": tables, "notes": notes,
            "issues": ctx.issues, "content_complete": None, "extraction_method": EXTRACTION_METHOD}
    return data, stats
