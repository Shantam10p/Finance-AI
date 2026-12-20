"""Write a fill plan into a copy of the blank master template, then check it.

- Only input cells are written; a template formula is never overwritten (a rule that points
  at a formula cell is checked against the formula's result instead).
- Values are in the template's unit (thousands by default), exact unless rounding = "line".
- The header rows get each column's statement basis and fiscal year; the cover sheet gets
  the customer, consolidation, currency and unit.
- Two sheets are added: Sources (every filled cell and where it came from) and Review
  (checks, conflicts between documents, lines not placed, cells to verify, assumptions).
- Excel recalculates every formula when the file is opened.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import column_index_from_string, get_column_letter

from .formula import Evaluator, Unsupported
from .mapper import Mapping, Plan, build_plan
from .template import blank, is_formula, label_key, load_template

DEFAULT_TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "credit_spread_template.xlsx"
_HEADER = Font(bold=True)
_NUMBER_FORMAT = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'


def fill_spreadsheet(case: dict, output_path: str | Path, template_path: str | Path = DEFAULT_TEMPLATE,
                     mapping: Mapping | None = None) -> dict:
    mapping = mapping or Mapping.load()
    cfg, out = mapping.template, mapping.output
    tmap = load_template(template_path, cfg)
    plan = build_plan(case, tmap, mapping)
    wb = openpyxl.load_workbook(template_path)
    scale = float(out.get("scale", 1))
    highlight = PatternFill("solid", fgColor=out["highlight"]) if out.get("highlight") else None
    label_col = column_index_from_string(cfg.label_column)

    # Header rows and cover sheet.
    header = wb[cfg.header_sheet]
    basis_labels = out.get("basis_labels", {})
    for col in plan.columns:
        header.cell(tmap.header_rows["basis"], col["column"]).value = basis_labels.get(col["basis"], col["basis"])
        header.cell(tmap.header_rows["date"], col["column"]).value = out["date_label"].format(**col)
        if col["basis"] == "unknown":
            plan.notes.append(f"FY {col['fiscal_year']}: statement basis not stated in "
                              f"{col['source_document']}; entered as {basis_labels.get('unknown')}")
    cover = wb[cfg.cover_sheet]
    cells = cfg.cover_cells
    consolidated = _consolidated(case)
    if consolidated is None:
        plan.notes.append("Consolidation is not stated in the documents; entered as Unconsolidated")
    for key, value in (("customer", case.get("company_name")),
                       ("consolidated", "Consolidated" if consolidated else "Unconsolidated"),
                       ("currency", _one(case, "currency")), ("amount_in", out.get("amount_in_label"))):
        if key in cells and value:
            cover[cells[key]].value = value

    # Figures.
    written = 0
    for fill in sorted(plan.fills.values(), key=lambda f: (f.sheet, f.row, f.column)):
        if fill.computed_by_template:
            continue
        ws = wb[fill.sheet]
        cell = ws.cell(fill.row, fill.column)
        if is_formula(cell.value):                          # belt and braces: never overwrite a formula
            raise RuntimeError(f"{fill.sheet}!{cell.coordinate} is a template formula")
        value = fill.amount / scale
        cell.value = round(value) if out.get("rounding") == "line" else round(value, 6)
        if cell.number_format == "General":
            cell.number_format = _NUMBER_FORMAT
        if highlight:
            cell.fill = highlight
        if fill.slot_label:
            label = ws.cell(fill.row, label_col)
            if blank(label.value):
                label.value = fill.slot_label
        written += 1

    checks = _run_checks(wb, tmap, mapping, plan, scale)
    _sources_sheet(wb, plan, scale)
    _review_sheet(wb, case, plan, checks)
    wb.calculation.fullCalcOnLoad = True
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)

    failed = [c for c in checks if c["status"] == "mismatch"]
    report = {
        "output": str(output_path),
        "template": str(template_path),
        "status": ("needs_review" if failed or plan.unmapped or case.get("conflicts") or plan.not_filled
                   else "completed"),
        "columns": plan.columns,
        "years_not_filled": plan.not_filled,
        "cells_written": written,
        "checks": checks,
        "unmapped": plan.unmapped,
        "notes": plan.notes,
        "conflicts": len(case.get("conflicts", [])),
    }
    output_path.with_suffix(".json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def _consolidated(case: dict):
    values = {d.get("consolidated") for d in case["documents"]} - {None}
    return values.pop() if len(values) == 1 else None


def _one(case: dict, key: str):
    values = {d.get(key) for d in case["documents"]} - {None}
    return values.pop() if len(values) == 1 else None


# --------------------------------------------------------------------------- checks

def _run_checks(wb, tmap, mapping: Mapping, plan: Plan, scale: float) -> list[dict]:
    ev = Evaluator(wb)
    tolerance = float(mapping.output.get("tolerance", 0.5))
    results = []
    for col in plan.columns:
        fy, c = col["fiscal_year"], col["column"]
        lines = plan.lines.get(fy, [])
        for check in mapping.checks:
            sheet, row = tmap.resolve(check["cell"])
            result = {"fiscal_year": fy, "check": check["name"], "cell": f"{sheet}!{get_column_letter(c)}{row}",
                      "template_value": None, "document_value": None, "difference": None, "source": None}
            try:
                result["template_value"] = round(ev.value(sheet, row, c), 3)
            except Unsupported as exc:
                results.append({**result, "status": "not evaluated", "detail": str(exc)})
                continue
            if check.get("zero"):
                expected, source = 0.0, "must be zero"
            else:
                patterns = [re.compile(p) for p in check.get("match", [])]
                hit = next((l for l in lines if l.statement == check.get("statement") and l.amount is not None
                            and l.fiscal_year_from == "column" and any(p.fullmatch(l.key) for p in patterns)), None)
                if hit is None:
                    results.append({**result, "status": "not printed",
                                    "detail": "no matching total printed in the source document"})
                    continue
                expected = hit.amount / scale
                source = f"{hit.document_id} p.{hit.page_number} '{hit.label}' {hit.raw_text}"
            diff = result["template_value"] - expected
            results.append({**result, "document_value": round(expected, 3), "difference": round(diff, 3),
                            "source": source, "status": "ok" if abs(diff) <= tolerance else "mismatch"})
        # Rules that point at a template formula (e.g. later years' retained earnings).
        for fill in plan.fills.values():
            if fill.computed_by_template and fill.column == c:
                value = round(ev.value(fill.sheet, fill.row, c), 3)
                diff = value - fill.amount / scale
                results.append({"fiscal_year": fy, "check": f"{fill.template_label} (template formula)",
                                "cell": f"{fill.sheet}!{get_column_letter(c)}{fill.row}", "template_value": value,
                                "document_value": round(fill.amount / scale, 3), "difference": round(diff, 3),
                                "source": "; ".join(fill.rules), "status": "ok" if abs(diff) <= tolerance else "mismatch"})
    return results


# --------------------------------------------------------------------------- added sheets

def _table(ws, start_row: int, title: str | None, headers: list[str], rows: list[list]) -> int:
    r = start_row
    if title:
        ws.cell(r, 1, title).font = Font(bold=True, size=12)
        r += 1
    for i, h in enumerate(headers, start=1):
        ws.cell(r, i, h).font = _HEADER
    r += 1
    if not rows:
        ws.cell(r, 1, "none")
        return r + 2
    for values in rows:
        for i, v in enumerate(values, start=1):
            ws.cell(r, i, v).alignment = Alignment(vertical="top", wrap_text=isinstance(v, str) and len(v) > 60)
        r += 1
    return r + 1


def _sources_sheet(wb, plan: Plan, scale: float) -> None:
    ws = wb.create_sheet("Sources")
    rows = []
    for f in sorted(plan.fills.values(), key=lambda f: (f.column, f.sheet, f.row)):
        for src, rule in zip(f.sources, f.rules):
            rows.append([f.fiscal_year, f"{f.sheet}!{get_column_letter(f.column)}{f.row}",
                         f.slot_label or f.template_label,
                         "template formula (checked)" if f.computed_by_template else round(f.amount / scale, 3),
                         src["document_id"], src["page_number"], src["label"], src["raw_text"],
                         src["entered"], rule])
    _table(ws, 1, None, ["Fiscal year", "Cell", "Template row", "Cell value", "Document", "Page", "Printed label",
                         "Printed figure", "Amount used", "Rule"], rows)
    for col, width in zip("ABCDEFGHIJ", (11, 26, 34, 14, 24, 6, 40, 18, 16, 80)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"


def _review_sheet(wb, case: dict, plan: Plan, checks: list[dict]) -> None:
    ws = wb.create_sheet("Review")
    r = _table(ws, 1, "Checks: template totals against the printed totals",
               ["Fiscal year", "Check", "Cell", "Template", "Document", "Difference", "Status", "Printed source"],
               [[c["fiscal_year"], c["check"], c["cell"], c["template_value"], c["document_value"], c["difference"],
                 c["status"], c.get("source") or c.get("detail")] for c in checks])
    r = _table(ws, r, "Columns",
               ["Fiscal year", "Column", "Basis", "Source document"],
               [[c["fiscal_year"], get_column_letter(c["column"]), c["basis"], c["source_document"]]
                for c in plan.columns])
    r = _table(ws, r, "Lines not placed (no rule matched): add a rule in mapping.toml or enter by hand",
               ["Fiscal year", "Document", "Page", "Printed label", "Printed figure", "Reason"],
               [[u["fiscal_year"], u["document_id"], u["page_number"], u["label"], u["raw_text"],
                 u.get("reason", f"no rule for this {u.get('side') or ''} {u.get('statement') or ''} line".replace("  ", " "))]
                for u in plan.unmapped])
    r = _table(ws, r, "Figures that differ between documents for the same year (the selected document is used)",
               ["Fiscal year", "Row", "Selected", "Page", "Printed", "Other document", "Page", "Printed"],
               [[c["fiscal_year"], c["row_label"], c["selected"]["document_id"], c["selected"]["page_number"],
                 c["selected"]["raw_text"], c["other"]["document_id"], c["other"]["page_number"], c["other"]["raw_text"]]
                for c in case.get("conflicts", [])])
    used = {(col["source_document"], col["fiscal_year"]) for col in plan.columns}
    flagged = [c for c in case["cells"] if c.get("needs_review") and (c["document_id"], c.get("fiscal_year")) in used]
    r = _table(ws, r, "Cells the extraction marked ambiguous, unreadable or missing",
               ["Document", "Page", "Table", "Row", "Column", "Printed", "Status"],
               [[c["document_id"], c["page_number"], c.get("table_title"), c.get("row_label"), c.get("column_header"),
                 c.get("raw_text"), c.get("status")] for c in flagged])
    r = _table(ws, r, "Assumptions and notes", ["Note"],
               [[n] for n in plan.notes + case.get("warnings", [])])
    _table(ws, r, "Lines deliberately not used", ["Fiscal year", "Document", "Page", "Printed label", "Printed figure"],
           [[i["fiscal_year"], i["document_id"], i["page_number"], i["label"], i["raw_text"]] for i in plan.ignored])
    for col, width in zip("ABCDEFGH", (12, 40, 30, 16, 16, 14, 14, 70)):
        ws.column_dimensions[col].width = width


def make_master_template(source: str | Path, target: str | Path = DEFAULT_TEMPLATE,
                         mapping: Mapping | None = None, reference: str | Path | None = None) -> dict:
    from .template import make_master
    mapping = mapping or Mapping.load()
    return make_master(source, target, mapping.template, reference)


__all__ = ["DEFAULT_TEMPLATE", "fill_spreadsheet", "make_master_template", "label_key"]
