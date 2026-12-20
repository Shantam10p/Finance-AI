"""The REST API, end to end: upload several PDFs -> extraction job -> filled spreadsheet.

Gemini is the FakeClient from test_extraction: nothing is sent to an external API.
"""

from __future__ import annotations

import io
import json
import time

import openpyxl
import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

import fixtures as fx
from api.main import create_app
from api.settings import ApiSettings
from test_extraction import SETTINGS, FakeClient, api_error, narrative_json

KEY = "test-key-1"
AUTH = {"X-API-Key": KEY}
PDF = "application/pdf"


# --------------------------------------------------------------------------- helpers

# (label, current year, comparative year, row type): a small but complete balance sheet.
AUDITED_ROWS = [
    ("Cash and cash equivalents", "100,000.00", "-", "line_item"),
    ("Trade and other receivables", "300,000.00", "-", "line_item"),
    ("Total Assets", "400,000.00", "-", "total"),
    ("Trade payables", "150,000.00", "-", "line_item"),
    ("Share capital", "250,000.00", "-", "line_item"),
    ("Total liabilities and equity", "400,000.00", "-", "total"),
]
PROVISIONAL_ROWS = [
    ("Cash and cash equivalents", "120,000.00", "100,000.00", "line_item"),
    ("Trade and other receivables", "380,000.00", "300,000.00", "line_item"),
    ("Total Assets", "500,000.00", "400,000.00", "total"),
    ("Trade payables", "200,000.00", "150,000.00", "line_item"),
    ("Share capital", "300,000.00", "250,000.00", "line_item"),
    ("Total liabilities and equity", "500,000.00", "400,000.00", "total"),
]


def balance_sheet(basis: str, headers: tuple[str, str], rows, company: str) -> str:
    """What the model returns for page 1 of a document."""
    return json.dumps({
        "statement_type": "statement_of_financial_position", "statement_title": "Balance Sheet",
        "statement_basis": basis, "consolidated": False, "company_name": company, "company_details": None,
        "reporting_periods": list(headers), "currency": "NPR", "unit": "Amount in NPR",
        "tables": [{"title": "Balance Sheet", "note_number": None, "statement_type": "statement_of_financial_position",
                    "currency": "NPR", "unit": None,
                    "columns": [{"column_index": i, "header": h, "period": h} for i, h in enumerate(headers)],
                    "rows": [{"label": label, "note_ref": None, "row_type": kind,
                              "cells": [{"column_index": 0, "raw_text": a, "status": "number"},
                                        {"column_index": 1, "raw_text": b, "status": "dash" if b == "-" else "number"}]}
                             for label, a, b, kind in rows],
                    "continued_from_previous_page": False, "continues_on_next_page": False}],
        "notes": [], "issues": [], "content_complete": True,
    })


AUDITED = balance_sheet("audited", ("32 Ashadh 2082", "31 Ashadh 2081"), AUDITED_ROWS, "Example Trading Pvt. Ltd.")
PROVISIONAL = balance_sheet("provisional", ("F.Y. 2082-83", "F.Y. 2081-82"), PROVISIONAL_ROWS,
                            "Example Trading Pvt Ltd")


def statement_pdf(path, marker: str, rows) -> bytes:
    """Page 1: the balance sheet as text (the same figures as the fake model's answer, so the
    text route validates); page 2: narrative notes."""
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60, 780, f"Balance Sheet {marker}")
    c.setFont("Helvetica", 10)
    for i, (label, a, b, _) in enumerate(rows):
        y = 740 - i * 20
        c.drawString(60, y, label)
        c.drawRightString(400, y, a)
        c.drawRightString(520, y, b)
    c.showPage()
    c.drawString(60, 780, "Notes to the financial statements - page two")
    c.save()
    return path.read_bytes()


def fake_model(prompt: str) -> str:
    if "page two" in prompt:
        return narrative_json()
    return AUDITED if "AUDITED-MARKER" in prompt else PROVISIONAL


@pytest.fixture
def pdfs(tmp_path):
    return {"audited.pdf": statement_pdf(tmp_path / "audited.pdf", "AUDITED-MARKER", AUDITED_ROWS),
            "provisional.pdf": statement_pdf(tmp_path / "provisional.pdf", "PROVISIONAL-MARKER", PROVISIONAL_ROWS)}


def make_client(tmp_path, workers=0, client_factory=None, **settings) -> TestClient:
    calls = []

    def factory():
        client = client_factory() if client_factory else FakeClient(default=fake_model)
        calls.append(client)
        return client

    app = create_app(ApiSettings(data_dir=tmp_path / "api", api_keys=(KEY,), workers=workers, **settings),
                     gemini_settings=lambda: SETTINGS, gemini_client=factory)
    tc = TestClient(app)
    tc.fake_clients = calls
    return tc


def upload(client, files: dict[str, bytes], **form):
    return client.post("/v1/ingestions", headers=AUTH, data={k: str(v).lower() for k, v in form.items()},
                       files=[("files", (name, io.BytesIO(data), PDF)) for name, data in files.items()])


def wait(client, extraction_id: str, timeout=60) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/v1/extractions/{extraction_id}", headers=AUTH).json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError("extraction did not finish")


# --------------------------------------------------------------------------- auth, health, errors

def test_health_is_open_and_everything_else_needs_a_key(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        ready = client.get("/readyz").json()
        assert set(ready["checks"]) >= {"data_dir_writable", "spreadsheet_template", "gemini_key_configured"}
        for headers in ({}, {"X-API-Key": "wrong"}):
            r = client.get("/v1/documents", headers=headers)
            assert r.status_code == 401
            assert r.headers["content-type"] == "application/problem+json"
            assert r.json()["code"] == "unauthorized" and r.json()["request_id"] == r.headers["X-Request-ID"]
        assert client.get("/v1/documents", headers=AUTH).status_code == 200


def test_app_refuses_to_start_without_keys(tmp_path):
    with pytest.raises(RuntimeError, match="API_KEYS"):
        create_app(ApiSettings(data_dir=tmp_path))
    create_app(ApiSettings(data_dir=tmp_path, auth_disabled=True))      # explicit opt-out for local use


def test_request_id_is_echoed_and_ids_cannot_reach_the_file_system(tmp_path):
    with make_client(tmp_path) as client:
        r = client.get("/v1/documents/doc_x", headers={**AUTH, "X-Request-ID": "abc-123"})
        assert r.status_code == 404 and r.json()["code"] == "document_not_found"
        assert r.headers["X-Request-ID"] == "abc-123" and r.headers["Cache-Control"] == "no-store"
        for bad in ("..%2F..%2Fmanifest", "doc_..", "ext_../../x"):
            assert client.get(f"/v1/documents/{bad}", headers=AUTH).status_code == 404
            assert client.get(f"/v1/extractions/{bad}", headers=AUTH).status_code == 404


# --------------------------------------------------------------------------- ingestion

def test_ingest_several_documents_and_reuse_duplicates(tmp_path, pdfs, caplog):
    with make_client(tmp_path) as client, caplog.at_level("DEBUG"):
        r = upload(client, pdfs)
        assert "audited.pdf" not in caplog.text            # client file names never reach the logs
        assert r.status_code == 201, r.text
        body = r.json()
        assert r.headers["Location"] == f"/v1/ingestions/{body['ingestion_id']}"
        assert [d["filename"] for d in body["documents"]] == ["audited.pdf", "provisional.pdf"]
        assert all(d["status"] == "completed" and d["total_pages"] == 2 and not d["duplicate"]
                   for d in body["documents"])
        assert body["extraction"] is None
        ids = [d["document_id"] for d in body["documents"]]
        assert all(i.startswith("doc_") for i in ids)        # opaque: no customer name in URLs

        again = upload(client, {"copy.pdf": pdfs["audited.pdf"]}).json()
        assert again["documents"][0]["document_id"] == ids[0] and again["documents"][0]["duplicate"]

        assert client.get(f"/v1/ingestions/{body['ingestion_id']}", headers=AUTH).json()["documents"][1]["document_id"] == ids[1]
        listing = client.get("/v1/documents", headers=AUTH, params={"limit": 1}).json()
        assert listing["total"] == 2 and len(listing["items"]) == 1


def test_ingestion_rejects_bad_files_all_or_nothing(tmp_path, pdfs):
    encrypted = fx.encrypted_pdf(tmp_path / "locked.pdf", "secret").read_bytes()
    with make_client(tmp_path, max_upload_mb=1, max_files=3) as client:
        r = upload(client, {"notes.txt": b"hello"})
        assert r.status_code == 415 and r.json()["code"] == "unsupported_media_type"
        r = upload(client, {"big.pdf": b"%PDF-1.7\n" + b"0" * (1024 * 1024 + 1)})
        assert r.status_code == 413 and r.json()["code"] == "file_too_large"
        r = upload(client, {"a.pdf": pdfs["audited.pdf"], "locked.pdf": encrypted})
        assert r.status_code == 422 and r.json()["code"] == "documents_rejected"
        assert [e["filename"] for e in r.json()["errors"]] == ["locked.pdf"]
        assert str(tmp_path) not in r.text                   # no server paths in errors
        r = upload(client, {f"{i}.pdf": pdfs["audited.pdf"] for i in range(4)})
        assert r.status_code == 413 and r.json()["code"] == "too_many_files"
        r = client.post("/v1/ingestions", headers=AUTH)
        assert r.status_code == 422 and r.json()["code"] == "invalid_request"


# --------------------------------------------------------------------------- extraction -> spreadsheet

def test_upload_with_extract_produces_the_spreadsheet(tmp_path, pdfs):
    with make_client(tmp_path) as client:
        r = upload(client, pdfs, extract=True)
        assert r.status_code == 201, r.text
        job = r.json()["extraction"]
        assert job["status"] == "succeeded", job["error"]
        ext = job["extraction_id"]
        result = job["result"]
        periods = {p["fiscal_year"]: p["statement_basis"] for p in result["periods"]}
        # 2081/82 comes from the audited document (preferred over the provisional's comparative).
        assert periods["2081/82"] == "audited" and periods["2082/83"] == "provisional"
        assert result["company_name"] == "Example Trading Pvt Ltd"       # as printed in the latest year's source
        assert result["conflicts"] == 0
        sheet = result["spreadsheet"]
        assert [(c["fiscal_year"], c["basis"]) for c in sheet["columns"]] == [("2081/82", "audited"),
                                                                              ("2082/83", "provisional")]
        assert sheet["cells_written"] == 8 and sheet["unmapped_lines"] == 0
        progress = job["progress"]
        assert (progress["percent"], progress["message"]) == (100, "Done: the spreadsheet is ready")
        assert (progress["documents_completed"], progress["pages_completed"], progress["pages_total"]) == (2, 4, 4)
        assert set(job["links"]) == {"self", "spreadsheet", "report", "cells"}

        xlsx = client.get(f"/v1/extractions/{ext}/spreadsheet", headers=AUTH)
        assert xlsx.status_code == 200 and xlsx.headers["content-type"].startswith("application/vnd.openxmlformats")
        assert f"{ext}_spread.xlsx" in xlsx.headers["content-disposition"]
        wb = openpyxl.load_workbook(io.BytesIO(xlsx.content))
        assert {"P&L", "Assets", "Liabilities & NW Recon", "Sources", "Review"} <= set(wb.sheetnames)
        assert [wb["P&L"]["C4"].value, wb["P&L"]["E4"].value] == ["Audited", "Provisional"]
        assets = wb["Assets"]
        cash_row = next(r for r in range(1, assets.max_row + 1) if assets.cell(r, 2).value == "Cash+Liquid Investments")
        assert [assets.cell(cash_row, 3).value, assets.cell(cash_row, 5).value] == [100, 120]   # thousands

        report = client.get(f"/v1/extractions/{ext}/report", headers=AUTH).json()
        assert "checks" in report and "output" not in report and str(tmp_path) not in json.dumps(report)

        cells = client.get(f"/v1/extractions/{ext}/cells", headers=AUTH,
                           params={"fiscal_year": "2081/82", "selected": True, "limit": 5}).json()
        assert cells["total"] > 0 and len(cells["items"]) <= 5
        assert all(c["fiscal_year"] == "2081/82" and c["selected"] for c in cells["items"])


def test_unit_given_at_upload_for_a_document_that_prints_none(tmp_path, pdfs):
    no_unit = json.loads(PROVISIONAL)                     # a provisional sheet with no unit anywhere
    no_unit.update(unit=None, currency=None)
    no_unit["tables"][0].update(unit=None, currency=None)
    no_unit = json.dumps(no_unit)

    def model(prompt: str) -> str:
        if "page two" in prompt:
            return narrative_json()
        return AUDITED if "AUDITED-MARKER" in prompt else no_unit

    files = lambda: [("files", (name, io.BytesIO(data), PDF)) for name, data in pdfs.items()]
    with make_client(tmp_path, client_factory=lambda: FakeClient(default=model)) as client:
        r = client.post("/v1/ingestions", headers=AUTH, data={"units": ["lakhs"]}, files=files())
        assert r.status_code == 422 and r.json()["code"] == "units_mismatch"
        r = client.post("/v1/ingestions", headers=AUTH, data={"units": ["", "furlongs"]}, files=files())
        assert r.status_code == 422 and r.json()["code"] == "unknown_unit"

        # No unit printed and none given: the provisional year is left out, and says why.
        sheet = upload(client, pdfs, extract=True).json()["extraction"]["result"]["spreadsheet"]
        assert [c["fiscal_year"] for c in sheet["columns"]] == ["2081/82"]
        assert [y["fiscal_year"] for y in sheet["years_not_filled"]] == ["2082/83"]
        assert "provisional.pdf prints no unit" in sheet["years_not_filled"][0]["reason"]

        # The same files again with the provisional's unit: every year is filled, in thousands.
        r = client.post("/v1/ingestions", headers=AUTH, data={"extract": "true", "units": ["", "lakhs"]}, files=files())
        assert r.status_code == 201, r.text
        body = r.json()
        assert [d["unit"] for d in body["documents"]] == [None, "lakhs"]
        result = body["extraction"]["result"]["spreadsheet"]
        assert [c["fiscal_year"] for c in result["columns"]] == ["2081/82", "2082/83"]
        assert result["years_not_filled"] == []
        provisional = client.get(f"/v1/documents/{body['documents'][1]['document_id']}", headers=AUTH).json()
        assert provisional["extraction"]["unit_source"] == "given_at_upload"
        assert provisional["extraction"]["unit_multiplier"] == 100_000
        ext = body["extraction"]["extraction_id"]
        wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/v1/extractions/{ext}/spreadsheet", headers=AUTH).content))
        assets = wb["Assets"]
        cash_row = next(r for r in range(1, assets.max_row + 1) if assets.cell(r, 2).value == "Cash+Liquid Investments")
        assert assets.cell(cash_row, 5).value == 12_000_000          # 120,000 lakhs = 12,000,000 thousands


def test_extraction_job_runs_in_the_background(tmp_path, pdfs):
    with make_client(tmp_path, workers=1) as client:
        ingestion = upload(client, pdfs).json()
        r = client.post("/v1/extractions", headers=AUTH, json={"ingestion_id": ingestion["ingestion_id"]})
        assert r.status_code == 202 and r.headers["Location"].endswith(r.json()["extraction_id"])
        assert r.json()["status"] in ("queued", "running", "succeeded")
        job = wait(client, r.json()["extraction_id"])
        assert job["status"] == "succeeded", job["error"]
        listed = client.get("/v1/extractions", headers=AUTH, params={"status": "succeeded"}).json()
        assert [j["extraction_id"] for j in listed["items"]] == [job["extraction_id"]]
        # Submitting again reuses every cached page: no further model calls.
        before = sum(len(c.calls) for c in client.fake_clients)
        again = wait(client, client.post("/v1/extractions", headers=AUTH,
                                         json={"document_ids": [d["document_id"] for d in ingestion["documents"]]}
                                         ).json()["extraction_id"])
        assert again["status"] == "succeeded"
        assert sum(len(c.calls) for c in client.fake_clients) == before
        assert all(d["pages_reused_from_cache"] == d["pages_completed"] for d in again["documents"])


def test_dry_run_calls_no_model_and_has_no_spreadsheet(tmp_path, pdfs):
    with make_client(tmp_path) as client:
        doc = upload(client, {"a.pdf": pdfs["audited.pdf"]}).json()["documents"][0]["document_id"]
        job = client.post("/v1/extractions", headers=AUTH, json={"document_ids": [doc], "dry_run": True}).json()
        assert job["status"] == "succeeded" and job["result"]["dry_run"]
        assert all(not c.calls for c in client.fake_clients)
        r = client.get(f"/v1/extractions/{job['extraction_id']}/spreadsheet", headers=AUTH)
        assert r.status_code == 409 and r.json()["code"] == "result_not_ready"


def test_extraction_request_validation(tmp_path, pdfs):
    with make_client(tmp_path) as client:
        ingestion = upload(client, pdfs).json()
        ids = [d["document_id"] for d in ingestion["documents"]]
        cases = [
            ({"ingestion_id": ingestion["ingestion_id"], "document_ids": ids}, 422, "invalid_request"),
            ({}, 422, "invalid_request"),
            ({"document_ids": ids, "pages": [1]}, 422, "pages_need_one_document"),
            ({"document_ids": ["doc_00000000000000000000"]}, 404, "document_not_found"),
            ({"ingestion_id": "ing_000000000000000000000000"}, 404, "ingestion_not_found"),
            ({"document_ids": ids, "unknown": 1}, 422, "invalid_request"),
        ]
        for body, status, code in cases:
            r = client.post("/v1/extractions", headers=AUTH, json=body)
            assert (r.status_code, r.json()["code"]) == (status, code), body


def test_model_failure_fails_the_job_without_leaking_details(tmp_path, pdfs):
    with make_client(tmp_path, client_factory=lambda: FakeClient(model_error=api_error(403))) as client:
        job = upload(client, {"a.pdf": pdfs["audited.pdf"]}, extract=True).json()["extraction"]
        assert job["status"] == "failed" and job["error"]["code"] == "gemini_not_configured"
        assert "links" in job and "spreadsheet" not in job["links"]


def test_unfinished_jobs_are_marked_failed_after_a_restart(tmp_path, pdfs):
    with make_client(tmp_path) as client:
        doc = upload(client, {"a.pdf": pdfs["audited.pdf"]}).json()["documents"][0]["document_id"]
        job = client.post("/v1/extractions", headers=AUTH, json={"document_ids": [doc], "dry_run": True}).json()
    path = tmp_path / "api" / "extractions" / job["extraction_id"] / "job.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**saved, "status": "running", "finished_at": None}), encoding="utf-8")
    with make_client(tmp_path) as client:
        job = client.get(f"/v1/extractions/{job['extraction_id']}", headers=AUTH).json()
        assert job["status"] == "failed" and job["error"]["code"] == "interrupted"


def test_delete_document(tmp_path, pdfs):
    with make_client(tmp_path) as client:
        doc = upload(client, {"a.pdf": pdfs["audited.pdf"]}).json()["documents"][0]["document_id"]
        assert client.delete(f"/v1/documents/{doc}", headers=AUTH).status_code == 204
        assert client.get(f"/v1/documents/{doc}", headers=AUTH).status_code == 404
        assert client.delete(f"/v1/documents/{doc}", headers=AUTH).status_code == 404


def test_openapi_documents_every_endpoint(tmp_path):
    with make_client(tmp_path) as client:
        spec = client.get("/openapi.json").json()
        paths = set(spec["paths"])
        assert {"/v1/ingestions", "/v1/ingestions/{ingestion_id}", "/v1/extractions",
                "/v1/extractions/{extraction_id}", "/v1/extractions/{extraction_id}/spreadsheet",
                "/v1/extractions/{extraction_id}/report", "/v1/extractions/{extraction_id}/cells",
                "/v1/documents", "/v1/documents/{document_id}", "/healthz", "/readyz"} <= paths
        assert "APIKeyHeader" in spec["components"]["securitySchemes"]


def test_test_page_is_served_with_a_strict_policy(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/ui/"
        page = client.get("/ui/")
        assert page.status_code == 200 and "Upload financial statements" in page.text
        assert "script-src 'self'" in page.headers["Content-Security-Policy"]
        assert client.get("/ui/app.js").status_code == 200
    with make_client(tmp_path / "off", ui_enabled=False) as client:
        assert client.get("/ui/").status_code == 404


def test_progress_is_reported_page_by_page(tmp_path, pdfs):
    seen = []
    with make_client(tmp_path) as client:
        jobs = client.app.state.jobs
        save = jobs.store.save_extraction
        jobs.store.save_extraction = lambda job: (seen.append(dict(job["progress"])), save(job))
        job = upload(client, pdfs, extract=True).json()["extraction"]
        assert job["status"] == "succeeded"
    messages = [s["message"] for s in seen]
    assert "Reading page 1 of 2 (document 1 of 2)" in messages
    assert "Reading page 2 of 2 (document 2 of 2)" in messages
    assert "Combining the documents by fiscal year" in messages
    percents = [s["percent"] for s in seen]
    assert percents == sorted(percents) and percents[-1] == 100           # only ever moves forward
