"""Phase 3: template reading, the formula evaluator, placement rules and the filled workbook.

Uses the blank master template in templates/ (labels and formulas only) and a synthetic
two-document case; no customer data and no API calls.
"""

from __future__ import annotations

import copy
import json
import shutil

import openpyxl
import pytest

from spreadsheet import DEFAULT_TEMPLATE, Mapping, build_plan, fill_spreadsheet, load_template, make_master
from spreadsheet.formula import Evaluator, Unsupported
from spreadsheet.template import is_formula

MAPPING = Mapping.load()
PL, ASSETS, LIAB = "P&L", "Assets", "Liabilities & NW Recon"
C, E = 3, 5


@pytest.fixture(scope="module")
def tmap():
    return load_template(DEFAULT_TEMPLATE, MAPPING.template)


# --------------------------------------------------------------------------- template

def test_template_separates_input_cells_from_formulas(tmap):
    pl, assets, liab = tmap.sheets[PL], tmap.sheets[ASSETS], tmap.sheets[LIAB]
    assert (8, C) in pl.input_cells and (7, C) not in pl.input_cells           # gross sales typed, net sales formula
    assert 51 in pl.calculated_rows and (51, C) not in pl.input_cells        # profit after tax
    assert (50, C) in liab.input_cells and (50, E) not in liab.input_cells   # retained earnings: first year only
    assert 53 in assets.calculated_rows                                      # total assets
    assert assets.slot_rows[assets.row("Other Non Current Assets")] == [37, 38, 39, 40, 41]
    assert tmap.header_rows == {"basis": 4, "date": 5}
    assert tmap.value_columns[:3] == [3, 5, 7]


def test_every_rule_target_exists(tmap):
    for rule in MAPPING.rules:
        sheet, _, label = (s.strip() for s in rule.target.partition("|"))
        if label.startswith("slot:"):
            tmap.sheets[sheet].row(label[5:].strip())
        else:
            tmap.resolve(rule.target)
    for check in MAPPING.checks:
        tmap.resolve(check["cell"])


def test_make_master_clears_customer_entries_and_keeps_template_formulas(tmp_path):
    filled = tmp_path / "filled.xlsx"
    wb = openpyxl.load_workbook(DEFAULT_TEMPLATE)
    wb[PL]["C8"] = 123456
    wb[PL]["Q8"] = "=O8+O8*15%"                       # an analyst's projection
    wb[LIAB]["C50"] = 2703
    wb[LIAB]["E23"] = "=158638-97125"                 # hand arithmetic
    wb[ASSETS]["B37"] = "Investments"                 # a custom label in an "other" row
    wb["Cover Sheet"]["C4"] = "Example Customer Pvt. Ltd."
    wb[PL]["C4"], wb[PL]["C5"] = "Audited", "FY 2081/82"
    wb.save(filled)
    unsure = make_master(filled, tmp_path / "no_reference.xlsx", MAPPING.template)
    assert "Assets!B37: Investments" in unsure["range_labels"]           # listed for a person to check
    master = tmp_path / "master.xlsx"
    cleared = make_master(filled, master, MAPPING.template, reference=DEFAULT_TEMPLATE)
    assert cleared["typed"] >= 2 and cleared["analyst_formulas"] == 2 and cleared["custom_labels"] == 1
    out = openpyxl.load_workbook(master)
    assert out[PL]["C8"].value is None and out[PL]["Q8"].value is None and out[LIAB]["E23"].value is None
    assert out[LIAB]["C50"].value is None and out[ASSETS]["B37"].value is None
    assert out["Cover Sheet"]["C4"].value is None
    assert out[PL]["C4"].value == "NA" and out[PL]["C5"].value is None
    assert out[PL]["C7"].value == "=SUM(C8-C9)" and out[LIAB]["E50"].value == "=C50+E70+'P&L'!E51"


# --------------------------------------------------------------------------- evaluator

def test_evaluator():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "P&L"
    other = wb.create_sheet("Liabilities & NW Recon")
    ws["C8"], ws["C9"], ws["AB12"], ws["C12"] = 100, 10, 5, " "
    ws["C7"] = "=SUM(C8-C9)"
    ws["C10"] = "=AB12*15%+C7"
    ws["C11"] = "=SUM(C7:C9, 1, C12)"
    other["C1"] = "='P&L'!C10-(-2)"
    other["C2"] = "=IF(C1>0,1,0)"
    other["C3"] = "=C3+1"
    ev = Evaluator(wb)
    assert ev.value("P&L", 7, 3) == 90 and ev.value("P&L", 10, 3) == pytest.approx(90.75)
    assert ev.value("P&L", 11, 3) == 201 and ev.value("Liabilities & NW Recon", 1, 3) == pytest.approx(92.75)
    for row in (2, 3):
        with pytest.raises(Unsupported):
            ev.value("Liabilities & NW Recon", row, 3)


# --------------------------------------------------------------------------- a synthetic case

class _Doc:
    def __init__(self, doc_id: str):
        self.doc_id, self.cells = doc_id, []

    def row(self, page, table, row, stype, label, fy, raw="", amount=None, row_type="line_item", title=None,
            note=None, header=None, fy_from="column", note_ref=None, status=None):
        self.cells.append({
            "document_id": self.doc_id, "page_number": page, "table_index": table, "row_index": row,
            "table_title": title, "note_number": note, "statement_type": stype, "row_label": label,
            "note_ref": note_ref, "row_type": row_type, "column_index": 0, "column_header": header or fy,
            "period": fy, "fiscal_year": fy, "fiscal_year_from": fy_from if fy else None, "raw_text": raw,
            "status": status or ("number" if amount else "blank"), "value": amount, "unit_multiplier": 1,
            "amount": amount, "needs_review": False, "source_image": "images/page_01.jpg"})

    def statement(self, page, stype, fy, rows):
        for i, (label, amount, *kind) in enumerate(rows):
            raw = f"{amount:,.2f}" if amount is not None else ""
            self.row(page, 0, i, stype, label, fy, raw, amount, kind[0] if kind else "line_item")


SFP, PNL, NOTE = "statement_of_financial_position", "statement_of_comprehensive_income", "notes_to_financial_statements"


def make_case() -> dict:
    aud, prov = _Doc("aud"), _Doc("prov")
    aud.statement(1, SFP, "2081/82", [
        ("ASSETS", None, "heading"), ("Property, plant and equipment", 1_000_000), ("Inventories", 200_000),
        ("Trade and other receivables", 300_000), ("Cash and cash equivalents", 100_000),
        ("Total Assets", 1_600_000, "total"), ("LIABILITIES AND EQUITY", None, "heading"),
        ("Bank loan", 400_000), ("Deposits", 50_000), ("Trade payables", 150_000), ("Share capital", 900_000),
        ("Retained earnings", 100_000), ("Total liabilities and equity", 1_600_000, "total")])
    aud.statement(2, PNL, "2081/82", [
        ("Revenue", 2_000_000), ("Cost of sales", -1_500_000), ("Gross profit", 500_000, "subtotal"),
        ("Administrative expenses", 200_000), ("Other expenses", 50_000), ("Depreciation", 60_000),
        ("Finance costs", 40_000), ("Profit before tax", 150_000, "subtotal"), ("Income tax expense", 50_000),
        ("Profit for the year", 100_000, "total")])
    ppe = "Note 5 Property, plant and equipment"
    for i, (label, land, vehicle) in enumerate([("Cost", None, None), ("32 Ashad 2082", 600_000, 500_000),
                                                ("Accumulated depreciation", None, None),
                                                ("32 Ashad 2082", 0, 100_000)]):
        dated = label[0].isdigit()
        for header, amount in (("Land", land), ("Vehicles", vehicle), ("Total", (land or 0) + (vehicle or 0))):
            aud.row(3, 0, i, NOTE, label, "2081/82" if dated else None, f"{amount:,.2f}" if amount else "-",
                    amount, "line_item" if dated else "heading", title=ppe, header=header,
                    fy_from="row_label", status="number" if amount else "dash")

    prov.statement(1, SFP, "2082/83", [
        ("ASSETS", None, "heading"), ("Property, Plant and Equipment", 900_000), ("Investments", 25_000),
        ("Inventories", 300_000), ("Trade & Other Receivable", 400_000), ("Cash and Cash Equivalents", 50_000),
        ("TOTAL ASSETS", 1_675_000, "total"), ("LIABILITIES & RESERVES", None, "heading"),
        ("Share Capital", 900_000), ("Reserve & Surplus", 200_000), ("Total Equity", 1_100_000, "total"),
        ("Loans and borrowings", 500_000), ("Trade & Other Payables", 75_000)])
    prov.cells[-2]["note_ref"] = "3.11"
    prov.cells[3]["note_ref"] = "3.5"
    prov.statement(2, PNL, "2082/83", [
        ("Revenue From Operation", 3_000_000), ("Cost of Goods/ Service Sold", 2_700_000),
        ("Employee Benefit Expenses", 100_000), ("Financials Expenses", 50_000),
        ("Net surplus/(deficit) before Taxation", 150_000, "subtotal"), ("Current Tax Expense", 30_000),
        ("Deferred Tax Expense", 20_000), ("SURPLUS/(DEFICIT) FOR THE YEAR", 100_000, "total"),
        ("Opening Reserve", 100_000)])
    for i, (label, amount, kind) in enumerate([("Finished Goods and Goods for Sale/use", 300_000, "line_item"),
                                               ("Total", 300_000, "total")]):
        prov.row(3, 0, i, NOTE, label, "2082/83", f"{amount:,.2f}", amount, kind, title="3.5 Inventories", note="3.5")
    for i, (label, amount, kind) in enumerate([("Hire Purchase Loan", 200_000, "line_item"),
                                               ("Permanent Working Capital Loan", 300_000, "line_item"),
                                               ("Balance at end of the year", 500_000, "total")]):
        prov.row(3, 1, i, NOTE, label, "2082/83", f"{amount:,.2f}", amount, kind,
                 title="3.11 Loans & Borrowings", note="3.11")

    return {
        "case_id": "example", "company_name": "Example Pvt. Ltd.", "warnings": [], "conflicts": [],
        "documents": [{"document_id": "aud", "consolidated": None, "currency": "NPR"},
                      {"document_id": "prov", "consolidated": None, "currency": "NPR"}],
        "periods": [{"fiscal_year": "2081/82", "source_document": "aud", "statement_basis": "audited",
                     "role": "current", "alternatives": []},
                    {"fiscal_year": "2082/83", "source_document": "prov", "statement_basis": "provisional",
                     "role": "current", "alternatives": []}],
        "cells": aud.cells + prov.cells,
    }


@pytest.fixture
def filled(tmp_path):
    report = fill_spreadsheet(make_case(), tmp_path / "example_spread.xlsx")
    return report, openpyxl.load_workbook(report["output"])


def test_fill_places_figures_in_thousands(filled):
    report, wb = filled
    pl, assets, liab = wb[PL], wb[ASSETS], wb[LIAB]
    assert [c["fiscal_year"] for c in report["columns"]] == ["2081/82", "2082/83"]
    assert (pl["C4"].value, pl["C5"].value, pl["E4"].value, pl["E5"].value) == \
        ("Audited", "FY 2081/82", "Provisional", "FY 2082/83")
    assert pl["G4"].value == "NA"
    # Audited year.
    assert pl["C8"].value == 2000 and pl["C11"].value == 1500             # cost printed (negative) entered positive
    assert pl["C34"].value == 250                                         # administrative + other expenses
    assert (pl["C23"].value, pl["C41"].value, pl["C49"].value) == (60, 40, 50)
    assert (assets["C28"].value, assets["C31"].value, assets["C34"].value) == (600, 500, -100)  # fixed-asset note
    assert assets["C14"].value == 200 and assets["C12"].value is None     # inventories, no note: finished goods
    assert liab["C14"].value == 50                                        # "Deposits" on the liabilities side
    assert (liab["C23"].value, liab["C10"].value, liab["C45"].value, liab["C50"].value) == (400, 150, 900, 100)
    # Provisional year.
    assert pl["E49"].value == 50                                          # current + deferred tax
    assert assets["E14"].value == 300                                     # inventories note: finished goods
    assert assets["E30"].value == 900                                     # no fixed-asset note: net, flagged
    assert (assets["B37"].value, assets["E37"].value) == ("Investments", 25)   # "other" row with its label
    assert (liab["E23"].value, liab["E27"].value) == (200, 300)          # loans note broken down
    assert wb["Cover Sheet"]["C4"].value == "Example Pvt. Ltd." and wb["Cover Sheet"]["C14"].value == "000s"
    assert any("printed negative" in n for n in report["notes"])
    assert any("no fixed-asset note" in n for n in report["notes"])


def test_fill_never_overwrites_template_formulas(filled):
    report, wb = filled
    master = openpyxl.load_workbook(DEFAULT_TEMPLATE)
    for name in (PL, ASSETS, LIAB, "Cash Flow", "Ratios", "Summary"):
        for row in master[name].iter_rows():
            for cell in row:
                if is_formula(cell.value):
                    assert wb[name][cell.coordinate].value == cell.value, f"{name}!{cell.coordinate}"
    assert wb[LIAB]["E50"].value == "=C50+E70+'P&L'!E51"                 # retained earnings roll-forward kept
    assert wb.calculation.fullCalcOnLoad


def test_checks_compare_template_totals_with_printed_totals(filled):
    report, _ = filled
    checks = {(c["fiscal_year"], c["check"]): c for c in report["checks"]}
    for fy in ("2081/82", "2082/83"):
        assert checks[(fy, "Balance sheet balances")]["status"] == "ok"
        assert checks[(fy, "Total assets")]["status"] == "ok"
        assert checks[(fy, "Profit after tax")]["status"] == "ok"
        assert checks[(fy, "Profit before tax")]["status"] == "ok"
    # Later years' retained earnings come from the template's roll-forward and are checked.
    roll = checks[("2082/83", "Retained Earnings (template formula)")]
    assert roll["status"] == "ok" and roll["template_value"] == pytest.approx(200)
    assert not [c for c in report["checks"] if c["status"] == "mismatch"]
    assert report["unmapped"] == [] and report["status"] == "completed"


def test_sources_and_review_sheets(filled):
    report, wb = filled
    sources = [[c.value for c in r] for r in wb["Sources"].iter_rows(min_row=2)]
    hire = next(r for r in sources if r[6] == "Hire Purchase Loan")
    assert hire[1] == "Liabilities & NW Recon!E23" and hire[4] == "prov" and "3.11" in hire[9]
    review = [c.value for r in wb["Review"].iter_rows() for c in r if c.value]
    assert "Balance sheet balances" in review and "Opening Reserve" in review   # ignored line listed
    saved = json.loads(open(report["output"].replace(".xlsx", ".json"), encoding="utf-8").read())
    assert saved["cells_written"] == report["cells_written"]


def test_unknown_line_is_reported_not_dropped(tmp_path):
    case = make_case()
    extra = copy.deepcopy(next(c for c in case["cells"] if c["row_label"] == "Employee Benefit Expenses"))
    extra.update(row_label="Crypto trading gains", row_index=99, raw_text="5,000.00", amount=5000.0, value=5000.0)
    case["cells"].append(extra)
    report = fill_spreadsheet(case, tmp_path / "x.xlsx")
    assert [u["label"] for u in report["unmapped"]] == ["Crypto trading gains"]
    assert report["status"] == "needs_review"
    review = [c.value for r in openpyxl.load_workbook(report["output"])["Review"].iter_rows() for c in r]
    assert "Crypto trading gains" in review


@pytest.mark.parametrize("label,key", [
    ("a) Property, plant and equipment", "property plant and equipment"),
    ("Less: cost of goods sold", "cost of goods sold"),
    ("e) Deferred tax assets (net)", "deferred tax assets"),
    ("(ii) Trade payables", "trade payables"),
    ("3.2 Revenue from operations", "revenue from operations"),
    ("b) Less: excise duties", "excise duties"),
    ("Cash and cash equivalents", "cash and cash equivalents"),
    ("Lessor deposits", "lessor deposits"),                  # "less" only as a whole word
    ("Additional paid-in capital", "additional paid in capital"),
])
def test_match_key_drops_printed_decoration(label, key):
    from spreadsheet.mapper import match_key
    assert match_key(label) == key


def cg_style_case() -> dict:
    """A statement printed like the CG Electronics audited report: list letters, "Less:",
    "(net)", a typo in the revenue label and borrowings under current liabilities."""
    aud = _Doc("aud")
    aud.statement(1, SFP, "2081/82", [
        ("ASSETS", None, "heading"), ("NON-CURRENT ASSETS", None, "heading"),
        ("c) Investments in associates", 15_000), ("d) Investments in equity instruments", 46_000),
        ("e) Deferred tax assets (net)", 1_000), ("Total non-current assets", 62_000, "total"),
        ("CURRENT ASSETS", None, "heading"), ("a) Inventories", 160_000), ("Trade receivable", 170_000),
        ("Cash and cash equivalent", 28_000), ("c) Other current assets", 10_000),
        ("Total current assets", 368_000, "total"), ("TOTAL ASSETS", 430_000, "total"),
        ("EQUITY AND LIABILITIES", None, "heading"), ("EQUITY", None, "heading"),
        ("Share capital", 139_000), ("Reserve and surplus", 100_000),
        ("NON-CURRENT LIABILITIES", None, "heading"), ("a) Other non-current liabilities", 17_000),
        ("CURRENT LIABILITIES", None, "heading"), ("a) Financial liabilities", None, "heading"),
        ("Borrowings", 133_000), ("Trade payables", 16_000), ("Other financial liabilities", 8_000),
        ("b) Other current liabilities", 17_000),
        ("TOTAL EQUITY AND LIABILITIES", 430_000, "total")])
    aud.statement(2, PNL, "2081/82", [
        ("Revenue form operations", 782_000), ("Less: excise duties", 79_000),
        ("Less: cost of goods sold", 475_000), ("Less: manufacturing expenses", 4_000),
        ("Gross profit", 224_000, "subtotal"), ("Profit for the year", 224_000, "total")])
    return {"case_id": "cg", "company_name": "Example Pvt. Ltd.", "warnings": [], "conflicts": [],
            "documents": [{"document_id": "aud", "consolidated": None, "currency": "NPR"}],
            "periods": [{"fiscal_year": "2081/82", "source_document": "aud", "statement_basis": "audited",
                         "role": "current", "alternatives": []}],
            "cells": aud.cells}


def test_cg_style_labels_are_all_placed(tmp_path):
    report = fill_spreadsheet(cg_style_case(), tmp_path / "cg.xlsx")
    assert report["unmapped"] == []
    wb = openpyxl.load_workbook(report["output"])
    pl, assets, liab = wb[PL], wb[ASSETS], wb[LIAB]
    assert (pl["C8"].value, pl["C9"].value, pl["C11"].value, pl["C13"].value) == (782, 79, 475, 4)
    assert assets["C14"].value == 160                                     # inventories: finished goods
    assert assets["C19"].value == 10                                      # other current assets: advances
    assert assets["C10"].value == 170                                     # trade receivable only
    other_nca = {assets[f"B{r}"].value: assets[f"C{r}"].value for r in range(37, 42) if assets[f"B{r}"].value}
    assert other_nca == {"c) Investments in associates": 15, "d) Investments in equity instruments": 46,
                         "e) Deferred tax assets (net)": 1}
    assert liab["C8"].value == 133 and liab["C23"].value is None          # current borrowings: short-term debt
    assert liab["C18"].value == 8 + 17                                    # other financial + other current


def test_borrowings_under_non_current_liabilities_are_term_loans(tmp_path):
    case = cg_style_case()
    labels = [c["row_label"] for c in case["cells"]]
    # Move "Borrowings" up under the NON-CURRENT LIABILITIES heading.
    borrowings = case["cells"].pop(labels.index("Borrowings"))
    at = labels.index("NON-CURRENT LIABILITIES") + 1
    case["cells"].insert(at, borrowings)
    for i, c in enumerate(case["cells"]):
        if c["page_number"] == 1:
            c["row_index"] = i
    wb = openpyxl.load_workbook(fill_spreadsheet(case, tmp_path / "x.xlsx")["output"])
    assert wb[LIAB]["C23"].value == 133 and wb[LIAB]["C8"].value is None


def sources_and_application_case(pnl_rows=None) -> dict:
    """A provisional statement printed like the CG Electronics one: "Source of fund" first, then
    "Application of fund" with current liabilities deducted, and both gross and net sales."""
    prov = _Doc("prov")
    prov.statement(1, SFP, "2082/83", [
        ("Source of fund:", None, "heading"), ("Share Capital", 139_500_000),
        ("Reserve fund & Accumulated profit", 220_500_000), ("Total Source of Fund", 360_000_000, "total"),
        ("Application of Fund:", None, "heading"), ("Non Current Assets After Depreciation", 163_600_000),
        ("Investment", 62_000_000), ("Current Assets, Deposit & Advance", None, "heading"),
        ("Inventories", 199_500_000), ("Receivables", 266_000_000), ("Deposit / Advance", 28_000_000),
        ("Cash & Bank Balance", 66_000_000), ("Total current assets (A )", 559_500_000, "subtotal"),
        ("Less : Current Liabilities & Provisions", None, "heading"), ("Sundry creditors", 22_000_000),
        ("Other liabilities/Provision", 52_800_000), ("Short term Loan", 350_300_000),
        ("Total Current Liabilities (B )", 425_100_000, "subtotal"),
        ("Net Current Assets ( A - B )", 134_400_000, "subtotal"),
        ("Total Application of fund", 360_000_000, "total")])
    prov.statement(2, PNL, "2082/83", pnl_rows or [
        ("Gross Sales", 714_500_000), ("Net Sales", 597_500_000), ("Other Non-operating Income", 10_200_000),
        ("Total Revenue", 607_700_000, "total"), ("Less : Cost of sales", 403_500_000),
        ("Less: Factory Overhead", 55_300_000), ("Staff bonus", 5_800_000), ("CSR Fund", 400_000)])
    return {"case_id": "prov", "company_name": "Example Pvt. Ltd.", "warnings": [], "conflicts": [],
            "documents": [{"document_id": "prov", "consolidated": None, "currency": "NPR"}],
            "periods": [{"fiscal_year": "2082/83", "source_document": "prov", "statement_basis": "provisional",
                         "role": "current", "alternatives": []}],
            "cells": prov.cells}


def _cell(wb, tmap, target):
    sheet, row = tmap.resolve(target)
    return wb[sheet].cell(row, C).value


def test_sources_and_application_of_funds(tmp_path, tmap):
    report = fill_spreadsheet(sources_and_application_case(), tmp_path / "prov.xlsx")
    assert report["unmapped"] == []
    wb = openpyxl.load_workbook(report["output"])
    expected = {
        "Liabilities & NW Recon | Equity": 139_500, "Liabilities & NW Recon | Retained Earnings": 220_500,
        "Liabilities & NW Recon | Trade Creditors": 22_000, "Liabilities & NW Recon | Payables/Provisions": 52_800,
        "Liabilities & NW Recon | Overdraft and Short Term Debt": 350_300,
        "Assets | Finished Goods": 199_500, "Assets | Trade Debtors": 266_000, "Assets | Advances": 28_000,
        "Assets | Cash+Liquid Investments": 66_000, "Assets | Other Equipment": 163_600,
        "P&L | Gross Sales/Revenue/Income": 714_500, "P&L | Less:Duty/Excise/Commissions": 117_000,
        "P&L | Other Operating Income": 10_200, "P&L | Cost of Material Consumed/Sales": 403_500,
        "P&L | Other Direct Costs": 55_300, "P&L | Provision for staff bonus": 5_800,
        "P&L | Extra-ordinary Expenses": 400,
    }
    assert {t: _cell(wb, tmap, t) for t in expected} == expected
    other_nca = {wb[ASSETS][f"B{r}"].value: wb[ASSETS][f"C{r}"].value for r in range(37, 42) if wb[ASSETS][f"B{r}"].value}
    assert other_nca == {"Investment": 62_000}
    checks = {c["check"]: c["status"] for c in report["checks"]}
    assert checks["Balance sheet balances"] == "ok" and checks["Net sales"] == "ok"


def test_application_of_funds_printed_first(tmp_path, tmap):
    case = sources_and_application_case()
    bs = [c for c in case["cells"] if c["page_number"] == 1]
    split = next(i for i, c in enumerate(bs) if c["row_label"].startswith("Application"))
    reordered = bs[split:] + bs[:split]
    for i, c in enumerate(reordered):
        c["row_index"] = i
    case["cells"] = reordered + [c for c in case["cells"] if c["page_number"] != 1]
    report = fill_spreadsheet(case, tmp_path / "prov.xlsx")
    assert report["unmapped"] == []
    wb = openpyxl.load_workbook(report["output"])
    assert _cell(wb, tmap, "Liabilities & NW Recon | Equity") == 139_500
    assert _cell(wb, tmap, "Assets | Trade Debtors") == 266_000


def test_net_sales_is_not_added_when_excise_is_printed(tmp_path, tmap):
    pnl = [("Gross Sales", 714_500_000), ("Less: Excise duty", 117_000_000), ("Net Sales", 597_500_000),
           ("Less : Cost of sales", 403_500_000)]
    case = sources_and_application_case(pnl)
    report = fill_spreadsheet(case, tmp_path / "prov.xlsx")
    wb = openpyxl.load_workbook(report["output"])
    assert _cell(wb, tmap, "P&L | Gross Sales/Revenue/Income") == 714_500
    assert _cell(wb, tmap, "P&L | Less:Duty/Excise/Commissions") == 117_000
    assert any(i["label"] == "Net Sales" for i in build_plan(case, tmap, MAPPING).ignored)


def test_slot_rows_are_only_those_every_column_adds_up(tmap):
    # The bank's workbook adds rows 37-41 in the first year but 37-40 in later years (fixed in our
    # master); a row that any year's total leaves out is never offered as a slot.
    assets = tmap.sheets[ASSETS]
    parent = assets.row("Other Non Current Assets")
    assert set(assets.slot_rows[parent]) <= set(range(37, 42))
    wb = openpyxl.load_workbook(DEFAULT_TEMPLATE)
    spans = {wb[ASSETS].cell(parent, c).value.split("(")[1].rstrip(")").replace(
        openpyxl.utils.get_column_letter(c), "") for c in tmap.value_columns}
    assert spans == {"37:41"}


def test_year_without_a_known_unit_is_not_filled(tmp_path):
    case = make_case()
    case["documents"][1].update(unit_assumed=True, source_file="Provisional Balance Sheet.pdf")
    report = fill_spreadsheet(case, tmp_path / "x.xlsx")
    assert [c["fiscal_year"] for c in report["columns"]] == ["2081/82"]
    [blocked] = report["years_not_filled"]
    assert blocked["fiscal_year"] == "2082/83" and "Provisional Balance Sheet.pdf prints no unit" in blocked["reason"]
    assert report["status"] == "needs_review"
    wb = openpyxl.load_workbook(report["output"])
    assert wb[PL]["E4"].value == "NA" and wb[PL]["E8"].value is None
    review = [c.value for r in wb["Review"].iter_rows() for c in r if c.value]
    assert any("FY 2082/83 not filled" in str(v) for v in review)


def test_rule_pointing_at_a_formula_is_checked_not_written(tmp_path):
    mapping = Mapping.load()
    revenue = next(r for r in mapping.rules if r.target == "P&L | Gross Sales/Revenue/Income")
    revenue.target = "P&L | Net Sales/Revenue/Income"                    # a formula row
    report = fill_spreadsheet(make_case(), tmp_path / "x.xlsx", mapping=mapping)
    wb = openpyxl.load_workbook(report["output"])
    assert wb[PL]["C7"].value == "=SUM(C8-C9)"
    assert any(c["check"] == "Net Sales/Revenue/Income (template formula)" for c in report["checks"])


def test_rounding_per_line(tmp_path):
    mapping = Mapping.load()
    mapping.output["rounding"] = "line"
    case = make_case()
    for c in case["cells"]:
        if c["row_label"] == "Revenue":
            c["amount"] = 2_000_400.75
    wb = openpyxl.load_workbook(fill_spreadsheet(case, tmp_path / "x.xlsx", mapping=mapping)["output"])
    assert wb[PL]["C8"].value == 2000 and isinstance(wb[PL]["C8"].value, int)


def test_too_many_years_for_the_template(tmap):
    case = make_case()
    case["periods"] = case["periods"] * 20
    with pytest.raises(ValueError, match="columns"):
        build_plan(case, tmap, MAPPING)


def test_custom_template_path(tmp_path):
    copy_path = tmp_path / "bank_template.xlsx"
    shutil.copy(DEFAULT_TEMPLATE, copy_path)
    report = fill_spreadsheet(make_case(), tmp_path / "y.xlsx", template_path=copy_path)
    assert report["template"] == str(copy_path)
