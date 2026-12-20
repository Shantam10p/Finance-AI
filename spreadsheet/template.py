"""Reading the bank's spreadsheet template: which cells are typed in, which are formulas.

Layout (configured in mapping.toml [template]):
- input sheets (P&L, Assets, Liabilities & NW Recon) have row labels in column B and one
  value column per fiscal year (C, E, G, ...); the columns in between hold percentages;
- the P&L has two header rows: statement basis ("Audited", "Provisional", ...) and date.

Cells are classified one by one, never by row, because the template mixes both in a row:
- a row is *calculated* when most of its year columns hold formulas referring to other cells
  (totals, the retained-earnings roll-forward). Its formulas are kept; a typed figure in it
  (e.g. the first year's retained earnings, C50) is an input cell;
- every other labelled row is an *input* row. A formula found in it (an analyst's projection
  such as =O8*1.15, or hand arithmetic such as =158638-97125) is customer work, not template.

make_master() turns a filled customer copy into a blank master on those rules, and
TemplateMap tells the writer exactly which cells it may fill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

_REF = re.compile(r"(?:'[^']+'|[A-Za-z_][\w .&]*)?!?\$?[A-Z]{1,3}\$?\d+")
_SUM_RANGE = re.compile(r"(?i)^=\s*SUM\(\s*\$?([A-Z]{1,3})\$?(\d+)\s*:\s*\$?([A-Z]{1,3})\$?(\d+)\s*\)\s*$")


def is_formula(value) -> bool:
    return isinstance(value, str) and value.startswith("=")


def refers_to_cells(value) -> bool:
    return is_formula(value) and bool(_REF.search(value[1:]))


def label_key(label) -> str:
    s = str(label or "").lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


@dataclass
class TemplateConfig:
    input_sheets: list[str]
    label_column: str = "B"
    first_value_column: str = "C"
    column_step: int = 2
    last_value_column: str = "BC"
    first_data_row: int = 6
    header_sheet: str = "P&L"
    basis_row_label: str = "Audited/Unaudited/Projections"
    date_row_label: str = "Date"
    unused_basis: str = "NA"
    cover_sheet: str = "Cover Sheet"
    cover_cells: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "TemplateConfig":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def value_columns(self) -> list[int]:
        first = column_index_from_string(self.first_value_column)
        last = column_index_from_string(self.last_value_column)
        return list(range(first, last + 1, self.column_step))


@dataclass
class SheetMap:
    name: str
    labels: dict[int, str]                       # row -> label as printed
    rows_by_key: dict[str, list[int]]            # label key -> rows
    calculated_rows: set[int]
    input_cells: set[tuple[int, int]]            # (row, column) the fill may write
    formula_cells: set[tuple[int, int]]
    slot_rows: dict[int, list[int]]              # SUM row -> its unlabelled input rows ("other" slots)
    sum_ranges: dict[int, tuple[int, int]] = field(default_factory=dict)   # SUM row -> rows it adds up

    def row(self, label: str) -> int:
        rows = self.rows_by_key.get(label_key(label), [])
        if not rows:
            raise KeyError(f"{self.name}: no row labelled {label!r}")
        if len(rows) > 1:
            raise KeyError(f"{self.name}: several rows labelled {label!r} ({rows}); give 'label @row'")
        return rows[0]


@dataclass
class TemplateMap:
    path: Path
    config: TemplateConfig
    value_columns: list[int]
    sheets: dict[str, SheetMap]
    header_rows: dict[str, int]                   # "basis" / "date" -> row on the header sheet

    def resolve(self, target: str) -> tuple[str, int]:
        """'Sheet | Row label' or 'Sheet | Row label @ 23' -> (sheet, row)."""
        sheet, _, label = (s.strip() for s in target.partition("|"))
        if sheet not in self.sheets:
            raise KeyError(f"unknown sheet in target {target!r}")
        label, _, row = (s.strip() for s in label.partition("@"))
        if row:
            row_n = int(row)
            if label_key(self.sheets[sheet].labels.get(row_n)) != label_key(label):
                raise KeyError(f"{target!r}: row {row_n} is labelled {self.sheets[sheet].labels.get(row_n)!r}")
            return sheet, row_n
        return sheet, self.sheets[sheet].row(label)


def _classify(ws, cfg: TemplateConfig, cols: list[int]) -> SheetMap:
    label_col = column_index_from_string(cfg.label_column)
    labels, rows_by_key, calculated, inputs, formulas, slots, ranges = {}, {}, set(), set(), set(), {}, {}
    for r in range(cfg.first_data_row, ws.max_row + 1):
        values = [ws.cell(r, c).value for c in cols]
        n_ref = sum(1 for v in values if refers_to_cells(v))
        for c, v in zip(cols, values):
            if is_formula(v):
                formulas.add((r, c))
        label = ws.cell(r, label_col).value
        if blank(label):
            continue
        labels[r] = str(label).strip()
        rows_by_key.setdefault(label_key(label), []).append(r)
        if n_ref * 2 > len(cols):
            calculated.add(r)
            inputs.update((r, c) for c, v in zip(cols, values) if not is_formula(v))
            # A slot must be added up in every column: the bank's workbook has totals whose range
            # differs between columns (e.g. rows 37-41 in the first year, 37-40 in later years).
            spans = [(int(m.group(2)), int(m.group(4))) for v in values
                     if isinstance(v, str) and (m := _SUM_RANGE.match(v))]
            if spans:
                ranges[r] = (min(s[0] for s in spans), max(s[1] for s in spans))   # widest: labels to clear
                lo, hi = max(s[0] for s in spans), min(s[1] for s in spans)       # narrowest: rows to fill
                slots[r] = [rr for rr in range(lo, hi + 1) if blank(ws.cell(rr, label_col).value)]
        else:
            inputs.update((r, c) for c in cols)
    # Unlabelled "other" slot rows under a SUM are inputs too (their label is written with the value).
    for rows in slots.values():
        for rr in rows:
            inputs.update((rr, c) for c in cols if (rr, c) not in formulas)
    return SheetMap(ws.title, labels, rows_by_key, calculated, inputs, formulas, slots, ranges)


def _header_rows(ws, cfg: TemplateConfig) -> dict[str, int]:
    label_col = column_index_from_string(cfg.label_column)
    found = {}
    for r in range(1, cfg.first_data_row):
        key = label_key(ws.cell(r, label_col).value)
        if key == label_key(cfg.basis_row_label):
            found["basis"] = r
        elif key == label_key(cfg.date_row_label):
            found["date"] = r
    if set(found) != {"basis", "date"}:
        raise ValueError(f"{ws.title}: header rows {cfg.basis_row_label!r} / {cfg.date_row_label!r} not found")
    return found


def load_template(path: str | Path, cfg: TemplateConfig) -> TemplateMap:
    path = Path(path)
    wb = openpyxl.load_workbook(path)
    cols = cfg.value_columns()
    missing = [s for s in cfg.input_sheets + [cfg.header_sheet] if s not in wb.sheetnames]
    if missing:
        raise ValueError(f"template {path.name} has no sheet(s) {missing}")
    sheets = {name: _classify(wb[name], cfg, cols) for name in cfg.input_sheets}
    return TemplateMap(path, cfg, cols, sheets, _header_rows(wb[cfg.header_sheet], cfg))


def make_master(source: str | Path, target: str | Path, cfg: TemplateConfig,
                reference: str | Path | None = None) -> dict:
    """Blank master from a filled copy: keep the template's formulas, clear all customer entries.

    Labels typed into the "other" rows under a SUM (e.g. "Investments" under Other Non Current
    Assets) cannot be told apart from template labels by looking at one file. With a
    ``reference`` master, labels that are blank there are cleared; without one, every label
    inside such a range is listed in ``range_labels`` for a person to check.
    """
    wb = openpyxl.load_workbook(source)
    ref = openpyxl.load_workbook(reference) if reference else None
    cols = cfg.value_columns()
    cleared = {"typed": 0, "analyst_formulas": 0, "custom_labels": 0, "range_labels": []}
    label_col = column_index_from_string(cfg.label_column)
    for name in cfg.input_sheets:
        ws = wb[name]
        smap = _classify(ws, cfg, cols)
        for r in range(cfg.first_data_row, ws.max_row + 1):
            for c in cols:
                cell = ws.cell(r, c)
                if blank(cell.value):
                    continue
                if not is_formula(cell.value):
                    cell.value = None
                    cleared["typed"] += 1
                elif r in smap.labels and r not in smap.calculated_rows:
                    cell.value = None                  # analyst's projection or hand arithmetic
                    cleared["analyst_formulas"] += 1
        for parent, (lo, hi) in smap.sum_ranges.items():
            for rr in range(lo, hi + 1):
                label = ws.cell(rr, label_col).value
                if blank(label):
                    continue
                if ref is not None and blank(ref[name].cell(rr, label_col).value):
                    ws.cell(rr, label_col).value = None
                    cleared["custom_labels"] += 1
                elif ref is None:
                    cleared["range_labels"].append(f"{name}!{cfg.label_column}{rr}: {label}")
    header = wb[cfg.header_sheet]
    rows = _header_rows(header, cfg)
    for c in cols:
        header.cell(rows["basis"], c).value = cfg.unused_basis
        header.cell(rows["date"], c).value = None
    cover = wb[cfg.cover_sheet]
    for ref in cfg.cover_cells.values():
        cover[ref].value = None
    wb.properties.creator = wb.properties.lastModifiedBy = None
    wb.properties.title = wb.properties.subject = wb.properties.description = None
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    wb.save(target)
    return cleared


def column_letter(c: int) -> str:
    return get_column_letter(c)
