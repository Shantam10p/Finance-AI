"""Local (PaddleOCR) and hybrid modes, and the benchmark scorer.

PaddleOCR itself is replaced by a fake engine returning PP-StructureV3-shaped results, so
these tests run without Paddle installed. Gemini is the FakeClient from test_extraction.
Nothing is sent to an external API.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

import fixtures as fx
from conftest import ROOT
from extraction import ExtractionConfig, GeminiSettings, run_extraction
from extraction.config import mode_from_env
from extraction.hybrid import ACCEPT_LOCAL, GEMINI_IMAGE, OCR_STRUCTURED, attach_ocr_provenance, decide, structured_text
from extraction.ocr_convert import classify_text, convert, html_to_grid, ink_in_cell
from extraction.schema import CellStatus, OutputPage
from ingestion import process_document
from test_extraction import FakeClient, extraction_json, narrative_json

sys.path.insert(0, str(ROOT / "benchmark"))
import run_benchmark as bench  # noqa: E402

CONFIG = ExtractionConfig()
SETTINGS = GeminiSettings(api_key=None, model="gemini-3.5-flash-lite")


# --------------------------------------------------------------------------- fake OCR results

def table_html(rows: list[list[str]]) -> str:
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<html><body><table><tbody>{body}</tbody></table></body></html>"


PNL_ROWS = [["Particulars", "Notes", "2081/82", "2080/81"],
            ["Revenue", "5", "12,500,000.00", "-"],
            ["Cost of sales", "5.1", "(8,200,000.00)", "-"],
            ["Gross profit", "", "4,300,000.00", "-"],
            ["Net profit", "", "2,703,279.39", "-"]]


def reduced(rows=PNL_ROWS, score=0.99, title="Statement of Profit or Loss", text_blocks=(), tables=True) -> dict:
    texts = [c for r in rows for c in r if c]
    blocks = [{"label": "paragraph_title", "bbox": [100, 60, 500, 80], "content": title}] if title else []
    blocks += [{"label": "text", "bbox": [100, 900 + 40 * i, 900, 930 + 40 * i], "content": t}
               for i, t in enumerate(text_blocks)]
    tabs = []
    if tables:
        blocks.append({"label": "table", "bbox": [100, 100, 1000, 400], "content": table_html(rows)})
        tabs = [{"html": table_html(rows), "bbox": [100, 100, 1000, 400], "cell_boxes": [],
                 "ocr": {"texts": texts, "scores": [score] * len(texts), "boxes": []}}]
    return {"width": 1240, "height": 1754, "blocks": blocks, "tables": tabs,
            "ocr": {"texts": texts + list(text_blocks), "scores": [score] * (len(texts) + len(text_blocks)),
                    "boxes": []}, "layout": [], "seconds": 1.5}


class FakeLocalOCR:
    settings = {"pipeline": "fake"}

    def __init__(self, result=None):
        self.result = result if result is not None else reduced()
        self.calls: list[Path] = []

    def analyse(self, image_path: Path) -> dict:
        self.calls.append(Path(image_path))
        return json.loads(json.dumps(self.result))


def scanned_pdf(path: Path, jpeg: Path, pages: int = 1) -> Path:
    c = canvas.Canvas(str(path), pagesize=A4)
    for _ in range(pages):
        fx._full_page_image(c, jpeg)
        c.showPage()
    c.save()
    return path


@pytest.fixture
def scanned_doc(tmp_path, scan_jpeg):
    process_document(scanned_pdf(tmp_path / "scan.pdf", scan_jpeg), tmp_path / "out", document_id="scan")
    return tmp_path / "out" / "scan"


@pytest.fixture
def digital_doc(tmp_path, logo_jpeg):
    process_document(fx.digital_pdf(tmp_path / "digital.pdf", logo_jpeg), tmp_path / "out", document_id="digital")
    return tmp_path / "out" / "digital"


# --------------------------------------------------------------------------- conversion

@pytest.mark.parametrize("raw,status", [
    ("", "blank"), ("-", "dash"), ("—", "dash"), ("0.00", "zero"), ("1,23,456.78", "number"),
    ("(8,200,000.00)", "number"), ("259.279,565.62", "ambiguous"), ("。", "unreadable"), (".", "unreadable"),
    ("Revenue", "text"),
])
def test_classify_text(raw, status):
    assert classify_text(raw).value == status


def test_html_grid_spans_and_boxes():
    html = ('<table><tr><td colspan="2">Head</td><td>C</td></tr>'
            '<tr><td rowspan="2">A</td><td>1</td><td>2</td></tr><tr><td>3</td><td>4</td></tr></table>')
    boxes = [[0, 0, 20, 10], [20, 0, 30, 10], [0, 10, 10, 30], [10, 10, 20, 20], [20, 10, 30, 20],
             [10, 20, 20, 30], [20, 20, 30, 30]]
    grid, consistent = html_to_grid(html, boxes)
    assert [[g.text for g in r] for r in grid] == [["Head", "", "C"], ["A", "1", "2"], ["", "3", "4"]]
    assert grid[0][1].spanned and grid[2][0].spanned and grid[1][1].bbox == [10, 10, 20, 20]
    assert consistent == 1                                        # only the last row has no spans


def test_degenerate_cell_box_rebuilt_from_row_and_column():
    html = table_html([["Label", "1.00", "2.00"], ["Other", "3.00", ""]])
    boxes = [[0, 0, 50, 20], [50, 0, 100, 20], [100, 0, 150, 20],
             [0, 20, 50, 40], [50, 20, 100, 40], [100, 29, 150, 31]]   # last one is 2 px high
    grid, _ = html_to_grid(html, boxes)
    assert grid[1][2].bbox == [100.0, 20.0, 150.0, 40.0]


def _cell_image(draw_fn) -> np.ndarray:
    img = Image.new("L", (200, 40), 235)
    draw = ImageDraw.Draw(img)
    draw.line([(0, 2), (199, 3)], fill=40, width=2)              # slightly skewed ruling line
    draw.line([(0, 37), (199, 37)], fill=40, width=2)
    draw_fn(draw)
    return np.asarray(img)


def test_ink_in_cell_dash_blank_and_ink():
    box, paper = [0, 0, 200, 40], 235.0
    assert ink_in_cell(_cell_image(lambda d: None), box, paper) == "blank"
    assert ink_in_cell(_cell_image(lambda d: d.rectangle([150, 19, 157, 20], fill=30)), box, paper) == "dash"
    assert ink_in_cell(_cell_image(lambda d: d.text((120, 14), "8,123.45", fill=20)), box, paper) == "ink"


def test_convert_fills_structure_and_leaves_semantics_unset():
    data, stats = convert(reduced())
    OutputPage.model_validate(data)
    table = data["tables"][0]
    assert table["title"] == "Statement of Profit or Loss"
    assert [c["header"] for c in table["columns"]] == ["2081/82", "2080/81"]
    assert all(c["period"] is None for c in table["columns"])     # not guessed
    assert table["statement_type"] is None and data["statement_type"] is None
    assert data["content_complete"] is None and data["company_name"] is None
    rows = {r["label"]: r for r in table["rows"]}
    assert rows["Revenue"]["note_ref"] == "5" and rows["Cost of sales"]["note_ref"] == "5.1"
    assert all(r["row_type"] is None for r in table["rows"])
    cos = rows["Cost of sales"]["cells"]
    assert cos[0]["value"] == -8200000.0 and cos[0]["status"] == "number" and cos[1]["status"] == "dash"
    assert stats["numeric_cells"] == 4 and stats["review_cells"] == 0
    assert data["extraction_method"] == table["extraction_method"] == "paddleocr_ppstructurev3"


def test_convert_flags_doubtful_cells():
    rows = [r[:] for r in PNL_ROWS] + [["Other income", "", "2", "-"], ["Misc", "", "259.279,565.62", "。"]]
    data, stats = convert(reduced(rows, score=0.99))
    cells = {r["label"]: r["cells"] for r in data["tables"][0]["rows"]}
    assert cells["Other income"][0]["needs_review"]                # "2" among x.xx figures
    assert cells["Misc"][0]["status"] == "ambiguous" and cells["Misc"][0]["needs_review"]
    assert cells["Misc"][1]["status"] == "unreadable" and cells["Misc"][1]["needs_review"]
    assert stats["format_outliers"] == 1 and len(data["issues"]) == stats["review_cells"] == 3
    low, _ = convert(reduced(score=0.80))
    assert all(c["needs_review"] for r in low["tables"][0]["rows"] for c in r["cells"] if c["status"] == "number")


def test_convert_cross_checks_digital_text_layer():
    data, stats = convert(reduced(), native_text="Revenue 12,500,000.00\nCost (8,200,000.00)\nGross 4,300,000.00")
    assert stats["text_layer_mismatches"] == 1                     # 2,703,279.39 is not in the text layer
    flagged = [c for r in data["tables"][0]["rows"] for c in r["cells"] if c["needs_review"]]
    assert [c["raw_text"] for c in flagged] == ["2,703,279.39"]


def test_convert_narrative_blocks_become_notes():
    data, stats = convert(reduced(title="Auditor's report", text_blocks=("We have audited ...", "Opinion ..."),
                                  tables=False))
    assert data["tables"] == []
    assert data["notes"] == [{"note_ref": None, "title": "Auditor's report", "text": "We have audited ...\n\nOpinion ..."}]


# --------------------------------------------------------------------------- hybrid decisions

def test_hybrid_decisions():
    _, clean = convert(reduced())
    assert decide(clean, CONFIG).kind == OCR_STRUCTURED
    _, low = convert(reduced(score=0.96))
    assert decide(low, CONFIG).kind == GEMINI_IMAGE                # confidence alone is not enough
    _, flagged = convert(reduced([r[:] for r in PNL_ROWS] + [["Misc", "", "259.279,565.62", "-"]]))
    d = decide(flagged, CONFIG)
    assert d.kind == GEMINI_IMAGE and "flagged" in d.reason
    _, narrative = convert(reduced(text_blocks=("Opinion ...",), tables=False))
    assert decide(narrative, CONFIG).kind == ACCEPT_LOCAL
    _, many = convert(reduced(text_blocks=("Totals 1,000.00 2,000.00 3,000.00 4,000.00 5,000.00 6,000.00 7,000.00",),
                              tables=False))
    assert decide(many, CONFIG).kind == GEMINI_IMAGE               # figures but no table found


def test_structured_text_and_provenance():
    local, _ = convert(reduced())
    text = structured_text(local)
    assert "| Revenue | 5 | 12,500,000.00 | - |" in text and "printed title: Statement of Profit or Loss" in text
    local["tables"][0]["rows"][0]["cells"][0]["bbox"] = [1, 2, 3, 4]
    gem = json.loads(extraction_json(amounts=("12,500,000.00", "(8,200,000.00)", "4,300,000.00", "2,703,279.38")))
    for r in gem["tables"][0]["rows"]:
        for c in r["cells"]:
            c["needs_review"] = False
    assert attach_ocr_provenance(gem, local) == 1                  # last figure differs by one digit
    cells = [r["cells"][0] for r in gem["tables"][0]["rows"]]
    assert cells[0]["bbox"] == [1, 2, 3, 4] and cells[0]["confidence"] == 0.99
    assert cells[3]["needs_review"] and gem["issues"][-1]["raw_text"] == "2,703,279.38"


# --------------------------------------------------------------------------- pipeline: local mode

def test_local_mode_offline_cached_and_schema_compatible(scanned_doc):
    ocr = FakeLocalOCR()
    doc = run_extraction(scanned_doc, SETTINGS, CONFIG, mode="local", local_ocr=ocr)   # no API key needed
    assert doc["mode"] == "local" and doc["model"] is None and doc["status"] == "completed"
    page = doc["pages"][0]
    assert page["route"] == "local_ocr" and page["extraction_method"] == "paddleocr_ppstructurev3"
    assert doc["totals"]["this_run"]["api_calls"] == 0
    assert len(ocr.calls) == 1 and ocr.calls[0].name == "page_01.jpg"   # the prepared (original) image
    record = json.loads((scanned_doc / "extraction_local" / "page_01.json").read_text(encoding="utf-8"))
    OutputPage.model_validate(record["data"])
    assert (scanned_doc / "ocr" / "page_01.json").is_file()
    assert not (scanned_doc / "extraction").exists()                    # gemini results untouched
    cells = doc["cells"]
    assert len(cells) == 8 and {c["status"] for c in cells} == {"number", "dash"}
    assert cells[0]["row_label"] == "Revenue" and cells[0]["column_header"] == "2081/82"
    assert cells[0]["value"] == 12500000.0 and cells[0]["source_image"] == "images/page_01.jpg"

    again = FakeLocalOCR()
    run_extraction(scanned_doc, SETTINGS, CONFIG, mode="local", local_ocr=again)
    assert not again.calls                                               # OCR result reused
    run_extraction(scanned_doc, SETTINGS, CONFIG, mode="local", local_ocr=again, force=True)
    assert len(again.calls) == 1


def test_local_mode_uses_corrected_orientation(tmp_path, scan_jpeg):
    sideways = tmp_path / "sideways.jpg"
    Image.open(scan_jpeg).transpose(Image.Transpose.ROTATE_90).save(sideways, quality=90)
    process_document(scanned_pdf(tmp_path / "s.pdf", sideways), tmp_path / "out", document_id="s")
    ocr = FakeLocalOCR()
    doc = run_extraction(tmp_path / "out" / "s", SETTINGS, CONFIG, mode="local", local_ocr=ocr)
    if doc["pages"][0]["orientation_correction"]:                        # corrected once, upstream
        assert ocr.calls[0] == tmp_path / "out" / "s" / "prepared_images" / "page_01.png"


def test_mode_from_env(monkeypatch):
    monkeypatch.setenv("EXTRACTION_MODE", "Hybrid")
    assert mode_from_env() == "hybrid"
    monkeypatch.setenv("EXTRACTION_MODE", "agents")
    with pytest.raises(ValueError):
        mode_from_env()


# --------------------------------------------------------------------------- pipeline: hybrid mode

def _hybrid(doc_dir, client, ocr, **kw):
    return run_extraction(doc_dir, SETTINGS, CONFIG, client=client, mode="hybrid", local_ocr=ocr, **kw)


def test_hybrid_clean_tables_send_structured_ocr_text_not_image(scanned_doc):
    client, ocr = FakeClient(default=extraction_json()), FakeLocalOCR()
    doc = _hybrid(scanned_doc, client, ocr)
    page = doc["pages"][0]
    assert page["route"] == OCR_STRUCTURED and page["hybrid_decision"] == OCR_STRUCTURED
    assert len(client.calls) == 1 and not client.calls[0]["images"]
    assert "| Revenue | 5 | 12,500,000.00 | - |" in client.calls[0]["prompt"]
    record = json.loads((scanned_doc / "extraction_hybrid" / "page_01.json").read_text(encoding="utf-8"))
    assert record["extraction_method"] == "hybrid_gemini_ocr_structured"
    assert record["data"]["statement_type"] == "statement_of_profit_or_loss"   # semantics from Gemini
    assert not any(c["needs_review"] for r in record["data"]["tables"][0]["rows"] for c in r["cells"])
    second = FakeClient()
    _hybrid(scanned_doc, second, FakeLocalOCR())
    assert not second.calls                                                    # cached


def test_hybrid_structured_route_falls_back_to_image_when_figures_invented(scanned_doc):
    invented = extraction_json(amounts=("12,500,000.00", "(8,200,000.00)", "9,999,999.99", "2,703,279.39"))
    client = FakeClient(script=[invented, extraction_json()])
    doc = _hybrid(scanned_doc, client, FakeLocalOCR())
    assert doc["pages"][0]["fallback_used"] and len(client.calls) == 2
    assert not client.calls[0]["images"] and client.calls[1]["images"]


def test_hybrid_doubtful_page_sends_image(scanned_doc):
    rows = [r[:] for r in PNL_ROWS] + [["Misc", "", "259.279,565.62", "-"]]
    client = FakeClient(default=extraction_json())
    doc = _hybrid(scanned_doc, client, FakeLocalOCR(reduced(rows)))
    page = doc["pages"][0]
    assert page["route"] == "image" and page["hybrid_decision"] == GEMINI_IMAGE
    assert len(client.calls) == 1 and client.calls[0]["images"]
    assert not any("figures_differ_from_local_ocr" in w for w in page["warnings"])


def test_hybrid_narrative_page_accepted_locally_without_api_call(scanned_doc):
    client = FakeClient()
    doc = _hybrid(scanned_doc, client, FakeLocalOCR(reduced(text_blocks=("Opinion ...",), tables=False)))
    assert doc["pages"][0]["route"] == "local_ocr" and not client.calls
    assert doc["totals"]["this_run"]["api_calls"] == 0


def test_hybrid_digital_page_uses_native_text_without_ocr(digital_doc):
    client, ocr = FakeClient(), FakeLocalOCR()
    doc = _hybrid(digital_doc, client, ocr)
    assert [p["route"] for p in doc["pages"]] == ["text", "text"]
    assert not ocr.calls and all(not c["images"] for c in client.calls)


def test_hybrid_dry_run_plans_without_api(scanned_doc):
    doc = run_extraction(scanned_doc, SETTINGS, CONFIG, mode="hybrid", local_ocr=FakeLocalOCR(), dry_run=True)
    assert doc["status"] == "planned" and doc["pages"][0]["route"] == OCR_STRUCTURED
    assert (scanned_doc / "extraction_hybrid" / "plan.json").is_file()


def test_gemini_mode_output_matches_common_schema(digital_doc):
    doc = run_extraction(digital_doc, SETTINGS, CONFIG, client=FakeClient(), mode="gemini")
    assert doc["pages"][0]["extraction_method"] == "gemini_text"
    record = json.loads((digital_doc / "extraction" / "page_01.json").read_text(encoding="utf-8"))
    OutputPage.model_validate(record["data"])
    assert record["data"]["tables"][0]["extraction_method"] == "gemini_text"
    assert doc["cells"][0]["value"] == 12500000.0


# --------------------------------------------------------------------------- benchmark scorer

GT = {"page_number": 4, "tables": [{"title": "T", "columns": ["2082", "2081"], "rows": [
    {"label": "Revenue", "note_ref": "5", "cells": ["1,000.50", "-"]},
    {"label": "Cost of sales", "note_ref": None, "cells": ["(400.25)", ""]},
    {"label": "Profit for the year 2082", "note_ref": None, "cells": ["600.25", "0"]}]}]}


def _as_extraction(gt_page: dict, swap=None) -> dict:
    def cell(k, raw):
        raw = (swap or {}).get(raw, raw)
        st = bench._gt_status(raw) if raw not in ("?",) else "unreadable"
        return {"column_index": k, "raw_text": raw, "status": st, "needs_review": raw == "?"}
    return {"tables": [{"columns": [{"column_index": k, "header": h} for k, h in enumerate(t["columns"])],
                        "rows": [{"label": r["label"], "cells": [cell(k, c) for k, c in enumerate(r["cells"])]}
                                 for r in t["rows"]]} for t in gt_page["tables"]]}


def test_benchmark_perfect_and_imperfect():
    perfect = bench.score_page(GT, _as_extraction(GT)).summary()
    assert perfect["figures_exact_pct"] == 100.0 and perfect["cells_correct_pct"] == 100.0
    assert perfect["negatives_exact"] == "1/1" and perfect["years_preserved"] == "3/3"
    bad = bench.score_page(GT, _as_extraction(GT, swap={"1,000.50": "1,000.80", "(400.25)": "?", "-": ""})).summary()
    assert bad["figures_exact"] == "1/3" and bad["figures_wrong_value"] == 1 and bad["figures_missing"] == 1
    assert bad["wrong_or_missing_flagged"] == "1/2"                 # only the unreadable one was flagged
    assert bad["dash_read_as_blank"] == 1 and bad["spurious_figures"] == "1/3"
    none = bench.score_page(GT, None).summary()
    assert none["figures_exact_pct"] == 0.0


def test_benchmark_aligns_split_tables_and_shifted_columns():
    ex = {"tables": [
        {"columns": [{"column_index": 0, "header": "Notes"}, {"column_index": 1, "header": "2082"},
                     {"column_index": 2, "header": "2081"}],
         "rows": [{"label": "Revenue", "cells": [{"column_index": 0, "raw_text": "5", "status": "number"},
                                                  {"column_index": 1, "raw_text": "1,000.50", "status": "number"},
                                                  {"column_index": 2, "raw_text": "-", "status": "dash"}]}]},
        {"columns": [], "rows": [
            {"label": "Cost of sales", "cells": [{"column_index": 1, "raw_text": "(400.25)", "status": "number"},
                                                 {"column_index": 2, "raw_text": "", "status": "blank"}]},
            {"label": "Profit for the year 2082", "cells": [
                {"column_index": 1, "raw_text": "600.25", "status": "number"},
                {"column_index": 2, "raw_text": "0", "status": "zero"}]}]}]}
    s = bench.score_page(GT, ex).summary()
    assert s["figures_exact"] == "3/3" and s["rows_aligned_pct"] == 100.0 and s["dash_correct"] == "1/1"


def test_ground_truth_file_is_consistent():
    path = ROOT / "benchmark" / "ground_truth" / "audited_financials_2081_82.json"
    if not path.is_file():
        pytest.skip("ground truth not present (kept out of version control)")
    gt = json.loads(path.read_text(encoding="utf-8"))
    assert gt["status"] == "transcribed_by_claude_pending_human_verification"
    for page in gt["pages"]:
        for t in page["tables"]:
            assert all(len(r["cells"]) == len(t["columns"]) for r in t["rows"])
    from decimal import Decimal
    for check in gt["arithmetic_checks"]:
        assert sum(Decimal(x.replace(",", "")) for x in check["sum"]) == Decimal(check["equals"].replace(",", ""))


def test_missing_paddle_stops_the_run(scanned_doc):
    from extraction.local_ocr import LocalOCRUnavailable

    class Broken(FakeLocalOCR):
        def analyse(self, image_path):
            raise LocalOCRUnavailable("PaddleOCR is not installed")

    with pytest.raises(LocalOCRUnavailable):
        run_extraction(scanned_doc, SETTINGS, CONFIG, mode="local", local_ocr=Broken())


def test_hybrid_reuses_identical_gemini_mode_request(scanned_doc):
    first = FakeClient(default=extraction_json())
    run_extraction(scanned_doc, SETTINGS, CONFIG, client=first, mode="gemini")
    assert len(first.calls) == 1
    rows = [r[:] for r in PNL_ROWS] + [["Misc", "", "259.279,565.62", "-"]]      # forces the image route
    second = FakeClient()
    doc = _hybrid(scanned_doc, second, FakeLocalOCR(reduced(rows)))
    assert not second.calls                                                    # same request: not paid twice
    record = json.loads((scanned_doc / "extraction_hybrid" / "page_01.json").read_text(encoding="utf-8"))
    assert record["cache_source"] == "gemini_mode" and record["usage"]["api_calls"] == 1
    assert record["extraction_method"] == "hybrid_gemini_image"
    assert record["data"]["tables"][0]["extraction_method"] == "hybrid_gemini_image"
    assert doc["pages"][0]["route"] == "image"
