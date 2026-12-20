"""Fiscal-year / unit normalisation, the document profile and multi-document cases.

Gemini is the FakeClient from test_extraction: nothing is sent to an external API.
"""

from __future__ import annotations

import json

import pytest

import fixtures as fx
from extraction import build_case, run_case
from extraction.periods import currency_code, fiscal_year, header_basis, normalise_company, unit_multiplier
from ingestion import process_document
from test_extraction import CONFIG, SETTINGS, FakeClient, narrative_json

import run_pipeline


# --------------------------------------------------------------------------- periods and units

@pytest.mark.parametrize("text,expected", [
    ("32 Ashadh 2082", "2081/82"),                       # year-end date
    ("31 Aashadh 2081", "2080/81"),
    ("32ND ASHAD 2083 ( 16TH JULY 2026)", "2082/83"),
    ("1 Shrawan 2082", "2081/82"),                       # opening balance = previous closing
    ("15 Poush 2082", "2082/83"),                        # mid-year date
    ("3/31/2081", "2080/81"),                            # month-first numeric BS date
    ("31/03/2081", "2080/81"),
    ("32.03.2083", "2082/83"),
    ("2081/03/31", "2080/81"),
    ("2081/82", "2081/82"),
    ("Figures As at the end of F.Y. 2082-83", "2082/83"),
    ("FY 2081/2082", "2081/82"),
    ("F.Y. 2081-82.", "2081/82"),
    ("FOR THE YEAR ENDED ON 32 ASHADH 2082 (16 JULY 2025)", "2081/82"),   # BS date wins over AD
    ("16 July 2025", "2081/82"),                         # AD only: closes FY 2081/82
    ("July 20, 2025", "2082/83"),
    ("Current Year", None),
    ("2081/85", None),                                   # not consecutive years
    ("12/11/2081", "2081/82"),                           # either day/month order: same year
    ("2/5/2081", None),                                  # day/month order changes the year: no guess
    ("082-083", "2082/83"),                              # BS year without the leading 2
    ("083-084 | Projected", "2083/84"),
    ("082/83", "2082/83"),
    ("FY 21/22", None),                                  # two digits: could be AD, not read
    ("082-084", None),
    (None, None),
])
def test_fiscal_year(text, expected):
    assert fiscal_year(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("083-084 | Projected", "projected"), ("Provisional | 082-083", "provisional"),
    ("Audited 2081/82", "audited"), ("Unaudited", "unaudited"), ("Un-audited", "unaudited"),
    ("Forecast FY 2084/85", "projected"), ("Budget", "projected"),
    ("Provisional/Projected", None),                     # names two bases: not decided by the header
    ("32 Ashadh 2082", None), (None, None),
])
def test_header_basis(text, expected):
    assert header_basis(text) == expected


@pytest.mark.parametrize("text,mult,currency", [
    ("Amount in NPR", 1, "NPR"), ("NRs.", 1, "NPR"), ("Rs. '000", 1000, "NPR"), ("in '000", 1000, None),
    ("Rs in lakhs", 100_000, "NPR"), ("NPR in crore", 10_000_000, "NPR"), ("USD million", 1_000_000, "USD"),
    ("2,000", None, None), (None, None, None),
])
def test_units_and_currency(text, mult, currency):
    assert unit_multiplier(text) == mult and currency_code(text) == currency


def test_company_names_compare_without_legal_suffix():
    assert normalise_company("Rajshree Trading Hub Pvt. Ltd") == normalise_company("Raj Shree Trading Hub Pvt.Ltd.")
    assert normalise_company("Rajshree Trading Hub") != normalise_company("Rajshree Traders")


# --------------------------------------------------------------------------- documents and cases

def statement(basis: str, headers: tuple[str, str], rows: list[tuple[str, str, str]], company="Example Pvt. Ltd.",
              unit="Amount in NPR") -> str:
    return json.dumps({
        "statement_type": "statement_of_financial_position", "statement_title": "Balance Sheet",
        "statement_basis": basis, "consolidated": None,
        "company_name": company, "company_details": None, "reporting_periods": list(headers),
        "currency": None, "unit": unit,
        "tables": [{"title": "Balance Sheet", "note_number": None, "statement_type": "statement_of_financial_position",
                    "currency": None, "unit": None,
                    "columns": [{"column_index": i, "header": h, "period": h} for i, h in enumerate(headers)],
                    "rows": [{"label": label, "note_ref": None, "row_type": "line_item",
                              "cells": [{"column_index": 0, "raw_text": a, "status": "number"},
                                        {"column_index": 1, "raw_text": b, "status": "number" if b != "-" else "dash"}]}
                             for label, a, b in rows],
                    "continued_from_previous_page": False, "continues_on_next_page": False}],
        "notes": [], "issues": [], "content_complete": True,
    })


def note_ppe() -> str:
    """A note whose columns are asset classes and whose rows carry the dates."""
    return json.dumps({
        "statement_type": "notes_to_financial_statements", "statement_title": None,
        "statement_basis": "unknown", "consolidated": None, "company_name": None, "company_details": None,
        "reporting_periods": [], "currency": None, "unit": None,
        "tables": [{"title": "Note 3.1 Property, plant and equipment", "note_number": None,
                    "statement_type": "notes_to_financial_statements", "currency": None, "unit": None,
                    "columns": [{"column_index": 0, "header": "Land", "period": None}],
                    "rows": [{"label": "32 Ashad 2083", "note_ref": None, "row_type": "total",
                              "cells": [{"column_index": 0, "raw_text": "35,617,750.00", "status": "number"}]}],
                    "continued_from_previous_page": False, "continues_on_next_page": False}],
        "notes": [], "issues": [], "content_complete": True,
    })


def make_doc(tmp_path, logo_jpeg, doc_id: str, page1: str, page2: str | None = None):
    pdf = fx.digital_pdf(tmp_path / f"{doc_id}.pdf", logo_jpeg)
    process_document(pdf, tmp_path / "out", document_id=doc_id)
    client = FakeClient(default=lambda prompt: (page2 or narrative_json()) if "page two" in prompt else page1)
    return tmp_path / "out" / doc_id, client


AUDITED = statement("audited", ("32 Ashadh 2082", "31 Ashadh 2081"),
                    [("Trade payables", "41,206,785.30", "-"), ("Total Assets", "311,982,845.01", "-")],
                    company="Rajshree Trading Hub Pvt. Ltd")
PROVISIONAL = statement("provisional", ("F.Y. 2082-83", "F.Y. 2081-82"),
                        [("Trade payables", "41,267,990.00", "37,819,856.72"),
                         ("Total Assets", "432,983,464.52", "311,982,845.01")],
                        company="Raj Shree Trading Hub Pvt.Ltd.")


def test_document_profile_and_normalised_cells(tmp_path, logo_jpeg):
    doc_dir, client = make_doc(tmp_path, logo_jpeg, "prov", PROVISIONAL, note_ppe())
    doc = run_case([doc_dir], "c", tmp_path / "out", SETTINGS, CONFIG, client=client)["documents"][0]
    extracted = json.loads((doc_dir / "extraction" / "extracted_document.json").read_text(encoding="utf-8"))
    profile = extracted["document_profile"]
    assert profile["statement_basis"] == "provisional" and doc["statement_basis"] == "provisional"
    assert profile["fiscal_years"] == ["2081/82", "2082/83"] and profile["current_fiscal_year"] == "2082/83"
    assert profile["currency"] == "NPR" and profile["unit_multiplier"] == 1 and not profile["unit_assumed"]
    assert [c["fiscal_year"] for c in extracted["tables"][0]["columns"]] == ["2082/83", "2081/82"]
    cell = next(c for c in extracted["cells"] if c["row_label"] == "Trade payables" and c["column_index"] == 1)
    assert cell["fiscal_year"] == "2081/82" and cell["fiscal_year_from"] == "column"
    assert cell["amount"] == pytest.approx(37_819_856.72)
    note = next(c for c in extracted["cells"] if c["table_title"].startswith("Note 3.1"))
    assert note["note_number"] == "3.1"                                     # parsed from the title
    assert note["fiscal_year"] == "2082/83" and note["fiscal_year_from"] == "row_label"


def test_case_prefers_audited_and_reports_conflicts(tmp_path, logo_jpeg):
    a_dir, a_client = make_doc(tmp_path, logo_jpeg, "audited", AUDITED)
    p_dir, p_client = make_doc(tmp_path, logo_jpeg, "provisional", PROVISIONAL)
    from extraction import run_extraction
    docs = [(p_dir, run_extraction(p_dir, SETTINGS, CONFIG, client=p_client)),     # order must not matter
            (a_dir, run_extraction(a_dir, SETTINGS, CONFIG, client=a_client))]
    case = build_case(docs, None, tmp_path / "out")

    assert case["case_id"] == "rajshreetradinghub"                        # same company, spelled differently
    assert not any("different companies" in w for w in case["warnings"])
    by_year = {p["fiscal_year"]: p for p in case["periods"]}
    assert by_year["2082/83"]["source_document"] == "provisional"
    assert by_year["2081/82"]["source_document"] == "audited"            # audited beats a provisional comparative
    assert by_year["2081/82"]["role"] == "current"
    assert by_year["2081/82"]["alternatives"][0] == {"document_id": "provisional", "statement_basis": "provisional",
                                                     "role": "comparative", "figures_compared": 2,
                                                     "figures_differing": 1}
    assert by_year["2080/81"]["source_document"] == "audited"
    [conflict] = case["conflicts"]
    assert conflict["row_label"] == "Trade payables" and conflict["fiscal_year"] == "2081/82"
    assert conflict["selected"]["amount"] == pytest.approx(41_206_785.30)
    assert conflict["other"]["amount"] == pytest.approx(37_819_856.72)
    selected = {(c["document_id"], c["fiscal_year"]) for c in case["cells"] if c["selected"]}
    assert ("provisional", "2081/82") not in selected and ("audited", "2081/82") in selected
    assert case["status"] == "needs_review"
    assert (tmp_path / "out" / "cases" / "rajshreetradinghub" / "case.json").is_file()


def test_case_warns_about_different_companies_and_unknown_basis(tmp_path, logo_jpeg):
    a_dir, a_client = make_doc(tmp_path, logo_jpeg, "a", AUDITED)
    other = statement("unknown", ("2082/83", "2081/82"), [("Total Assets", "1,000.00", "900.00")],
                      company="Another Company Ltd")
    b_dir, b_client = make_doc(tmp_path, logo_jpeg, "b", other)
    from extraction import run_extraction
    case = build_case([(a_dir, run_extraction(a_dir, SETTINGS, CONFIG, client=a_client)),
                       (b_dir, run_extraction(b_dir, SETTINGS, CONFIG, client=b_client))], "x", tmp_path / "out")
    assert any("different companies" in w for w in case["warnings"])
    assert any("b: statement basis not stated" in w for w in case["warnings"])
    assert case["case_id"] == "x"


def wide_statement(page_basis: str, headers: list[str], rows: list[tuple[str, list[str]]],
                   company="Rajshree Trading Hub Pvt. Ltd", unit: str | None = "Amount in NPR") -> str:
    """A balance sheet with any number of year columns."""
    return json.dumps({
        "statement_type": "statement_of_financial_position",
        "statement_title": "Provisional/Projected Balance Sheet", "statement_basis": page_basis,
        "consolidated": None, "company_name": company, "company_details": None,
        "reporting_periods": headers, "currency": None, "unit": unit,
        "tables": [{"title": "Balance Sheet", "note_number": None, "statement_type": "statement_of_financial_position",
                    "currency": None, "unit": None,
                    "columns": [{"column_index": i, "header": h, "period": None} for i, h in enumerate(headers)],
                    "rows": [{"label": label, "note_ref": None, "row_type": "line_item",
                              "cells": [{"column_index": i, "raw_text": v, "status": "number"}
                                        for i, v in enumerate(values)]}
                             for label, values in rows],
                    "continued_from_previous_page": False, "continues_on_next_page": False}],
        "notes": [], "issues": [], "content_complete": True,
    })


# Like the CG Electronics sheet: a provisional year, a "Projected" year, then unlabelled later years.
PROV_PROJ_HEADERS = ["082-083 | Provisional", "083-084 | Projected", "084-085", "085-086"]
PROV_PROJ_ROWS = [("Trade payables", ["45,000.00", "50,000.00", "55,000.00", "60,000.00"]),
                  ("Total Assets", ["450,000.00", "500,000.00", "550,000.00", "600,000.00"])]


@pytest.mark.parametrize("page_basis", ["provisional", "projected", "unknown"])
def test_basis_is_decided_per_year_from_column_headers(tmp_path, logo_jpeg, page_basis):
    # Whatever single basis the page is given, each year keeps the basis its column states.
    doc_dir, client = make_doc(tmp_path, logo_jpeg, "pp", wide_statement(page_basis, PROV_PROJ_HEADERS, PROV_PROJ_ROWS))
    from extraction import run_extraction
    extracted = run_extraction(doc_dir, SETTINGS, CONFIG, client=client)
    profile = extracted["document_profile"]
    assert profile["year_basis"] == {"2082/83": "provisional", "2083/84": "projected",
                                     "2084/85": "projected", "2085/86": "projected"}
    assert profile["current_fiscal_year"] == "2082/83"          # the latest year not projected
    assert profile["statement_basis"] == "provisional"
    columns = extracted["tables"][0]["columns"]
    assert [c["basis_from"] for c in columns] == ["column_header", "column_header",
                                                  "after_projected_column", "after_projected_column"]
    basis_of = {c["fiscal_year"]: c["statement_basis"] for c in extracted["cells"] if c["row_label"] == "Total Assets"}
    assert basis_of == profile["year_basis"]


def test_case_takes_provisional_and_projected_years_from_one_document(tmp_path, logo_jpeg):
    a_dir, a_client = make_doc(tmp_path, logo_jpeg, "audited", AUDITED)
    p_dir, p_client = make_doc(tmp_path, logo_jpeg, "pp", wide_statement("projected", PROV_PROJ_HEADERS, PROV_PROJ_ROWS))
    from extraction import run_extraction
    case = build_case([(p_dir, run_extraction(p_dir, SETTINGS, CONFIG, client=p_client)),
                       (a_dir, run_extraction(a_dir, SETTINGS, CONFIG, client=a_client))], None, tmp_path / "out")
    got = {p["fiscal_year"]: (p["source_document"], p["statement_basis"], p["role"]) for p in case["periods"]}
    assert got == {"2080/81": ("audited", "audited", "comparative"),
                   "2081/82": ("audited", "audited", "current"),
                   "2082/83": ("pp", "provisional", "current"),
                   "2083/84": ("pp", "projected", "projection"),
                   "2084/85": ("pp", "projected", "projection"),
                   "2085/86": ("pp", "projected", "projection")}


def test_a_projected_year_never_beats_a_reported_one(tmp_path, logo_jpeg):
    # The projections document also projects 2082/83; the provisional document reports it.
    p_dir, p_client = make_doc(tmp_path, logo_jpeg, "prov", PROVISIONAL)
    j_dir, j_client = make_doc(tmp_path, logo_jpeg, "proj", wide_statement(
        "unknown", ["2082/83 | Projected", "2083/84 | Projected"],
        [("Total Assets", ["999,999.00", "1,100,000.00"])]))
    from extraction import run_extraction
    case = build_case([(j_dir, run_extraction(j_dir, SETTINGS, CONFIG, client=j_client)),
                       (p_dir, run_extraction(p_dir, SETTINGS, CONFIG, client=p_client))], None, tmp_path / "out")
    by_year = {p["fiscal_year"]: p for p in case["periods"]}
    assert by_year["2082/83"]["source_document"] == "prov"
    assert by_year["2082/83"]["alternatives"][0]["statement_basis"] == "projected"
    assert by_year["2083/84"]["source_document"] == "proj"


@pytest.mark.parametrize("printed,given,mult,source,warned", [
    (None, None, 1, "assumed", "none given at upload"),
    (None, 100_000, 100_000, "given_at_upload", None),             # e.g. a provisional sheet in lakhs
    ("Amount in NPR", 100_000, 1, "printed", "differs from the printed unit"),   # printed unit wins
    ("Amount in NPR", None, 1, "printed", None),
])
def test_unit_given_at_upload_fills_only_a_missing_unit(tmp_path, logo_jpeg, printed, given, mult, source, warned):
    doc_dir, client = make_doc(tmp_path, logo_jpeg, "pp",
                               wide_statement("provisional", PROV_PROJ_HEADERS, PROV_PROJ_ROWS, unit=printed))
    from extraction import run_extraction
    extracted = run_extraction(doc_dir, SETTINGS, CONFIG, client=client, unit_override=given)
    profile = extracted["document_profile"]
    assert (profile["unit_multiplier"], profile["unit_source"]) == (mult, source)
    assert profile["unit_assumed"] == (source == "assumed")
    if warned:
        assert any(warned in w for w in profile["warnings"])
    else:
        assert not any("unit" in w for w in profile["warnings"])
    cell = next(c for c in extracted["cells"] if c["row_label"] == "Total Assets" and c["fiscal_year"] == "2082/83")
    assert cell["amount"] == pytest.approx(450_000 * mult)


def test_cli_rejects_pages_with_several_documents(tmp_path):
    with pytest.raises(SystemExit):
        run_pipeline.main(["--document-dir", str(tmp_path / "a"), str(tmp_path / "b"), "--pages", "1"])
    with pytest.raises(SystemExit):
        run_pipeline.main([])
