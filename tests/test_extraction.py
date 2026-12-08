"""Phase 2: orientation, routing, validation and the pipeline with a mocked Gemini client.

No test sends anything to an external API.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from google.genai import errors
from PIL import Image

import fixtures as fx
from conftest import SAMPLES
from extraction import ExtractionConfig, GeminiSettings, run_extraction
from extraction.gemini import GeminiConfigError
from extraction.orientation import OrientationClassifier, correct_orientation
from extraction.routing import IMAGE, IMAGE_OCR, IMAGE_TEXT, SKIP, TEXT, route_page
from extraction.validation import parse_amount, validate_response
from ingestion import process_document

CONFIG = ExtractionConfig()
SETTINGS = GeminiSettings(api_key=None, model="gemini-3.5-flash-lite",
                          input_price_per_million=0.30, output_price_per_million=2.50)


# --------------------------------------------------------------------------- helpers

def extraction_json(amounts=("12,500,000.00", "(8,200,000.00)", "4,300,000.00", "2,703,279.39"),
                    complete=True, extra_cells=None) -> str:
    labels = ["Revenue", "Cost of sales", "Gross profit", "Net profit"]
    rows = [{"label": l, "note_ref": None, "row_type": "line_item",
             "cells": [{"column_index": 0, "raw_text": a, "status": "number"}]}
            for l, a in zip(labels, amounts)]
    if extra_cells:
        rows.append({"label": "Other", "note_ref": None, "row_type": "line_item", "cells": extra_cells})
    return json.dumps({
        "statement_type": "statement_of_profit_or_loss", "statement_title": "Statement of Profit or Loss",
        "statement_basis": "unknown", "consolidated": None,
        "company_name": "Example Pvt. Ltd.", "company_details": None, "reporting_periods": ["2081/82"],
        "currency": "NPR", "unit": None,
        "tables": [{"title": "Statement of Profit or Loss", "note_number": None,
                    "statement_type": "statement_of_profit_or_loss",
                    "currency": "NPR", "unit": None,
                    "columns": [{"column_index": 0, "header": "2081/82", "period": "2081/82"}],
                    "rows": rows, "continued_from_previous_page": False, "continues_on_next_page": False}],
        "notes": [], "issues": [], "content_complete": complete,
    })


def narrative_json() -> str:
    return json.dumps({
        "statement_type": "notes_to_financial_statements", "statement_title": "Notes to the financial statements",
        "statement_basis": "unknown", "consolidated": None,
        "company_name": None, "company_details": None, "reporting_periods": [], "currency": None, "unit": None,
        "tables": [], "notes": [{"note_ref": None, "title": None, "text": "Notes to the financial statements"}],
        "issues": [], "content_complete": True,
    })


def page_aware_response(prompt: str) -> str:
    """Answer like a faithful model: the digital fixture's page 2 has no figures."""
    return narrative_json() if "page two" in prompt else extraction_json()


def response(text: str, prompt_tokens=1000, output_tokens=300, thoughts=50):
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(prompt_token_count=prompt_tokens, candidates_token_count=output_tokens,
                                       thoughts_token_count=thoughts),
        candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
    )


class FakeClient:
    """Stands in for google.genai.Client. ``script`` items are responses or exceptions."""

    def __init__(self, script=None, default=None, model_error=None):
        self.script = list(script or [])
        self.default = default if default is not None else page_aware_response
        self.model_error = model_error
        self.calls: list[dict] = []
        self.models = self

    def get(self, model):
        if self.model_error:
            raise self.model_error
        return SimpleNamespace(name=f"models/{model}", supported_actions=["generateContent"],
                               input_token_limit=1_048_576, output_token_limit=65_536)

    def generate_content(self, model, contents, config):
        images = [p for p in contents if not isinstance(p, str)]
        prompt = next(p for p in contents if isinstance(p, str))
        self.calls.append({"model": model, "images": images, "prompt": prompt, "config": config})
        item = self.script.pop(0) if self.script else self.default
        if callable(item):
            item = item(prompt)
        if isinstance(item, Exception):
            raise item
        return item if hasattr(item, "text") else response(item)


def api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"code": code, "message": "test", "status": "TEST"}})


def image_bytes(part) -> bytes:
    return part.inline_data.data


def _run(doc_dir, client, **kw):
    return run_extraction(doc_dir, SETTINGS, CONFIG, client=client, **kw)


@pytest.fixture
def digital_doc(tmp_path, logo_jpeg):
    pdf = fx.digital_pdf(tmp_path / "digital.pdf", logo_jpeg)
    process_document(pdf, tmp_path / "out", document_id="digital")
    return tmp_path / "out" / "digital"


@pytest.fixture(scope="module")
def classifier():
    return OrientationClassifier(CONFIG.orientation_model, CONFIG.orientation_min_confidence,
                                 CONFIG.orientation_min_margin)


@pytest.fixture(scope="module", params=[("audited_financials_2081_82.pdf", {7: 90, 12: 90}),
                                        ("audit_report_81_82.pdf", {6: 270, 7: 270, 14: 270})])
def sample_doc(request, tmp_path_factory):
    name, expected = request.param
    if not (SAMPLES / name).exists():
        pytest.skip(f"benchmark sample not present: {name}")
    out = tmp_path_factory.mktemp("p2")
    process_document(SAMPLES / name, out, document_id="doc")
    return out / "doc", expected


# --------------------------------------------------------------------------- orientation

def test_sideways_pages_detected_and_corrected(sample_doc):
    doc_dir, expected = sample_doc
    manifest = json.loads((doc_dir / "manifest.json").read_text(encoding="utf-8"))
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (doc_dir / "images").iterdir()}
    plan = run_extraction(doc_dir, SETTINGS, CONFIG, dry_run=True)

    corrected = {p["page_number"]: p["orientation_correction"] for p in plan["pages"] if p["orientation_correction"]}
    assert corrected == expected
    assert sorted(p.name for p in (doc_dir / "prepared_images").iterdir()) == \
        [f"page_{n:02d}.png" for n in sorted(expected)]                     # corrected images only
    for page in plan["pages"]:
        assert "orientation_uncertain" not in page["warnings"]
        n = page["page_number"]
        if n in expected:
            original = Image.open(doc_dir / manifest["pages"][n - 1]["image_file"])
            fixed = Image.open(doc_dir / page["prepared_image"])
            assert fixed.size == (original.height, original.width)
            # Exact rotation of the original pixels: nothing resampled or recompressed.
            assert np.array_equal(np.asarray(fixed), np.asarray(correct_orientation(original, expected[n])))
        else:
            assert page["prepared_image"] == manifest["pages"][n - 1]["image_file"]  # unchanged original
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (doc_dir / "images").iterdir()}
    assert before == after                                                   # Phase 1 artifacts untouched
    assert not any((doc_dir / "extraction").glob("page_*.json"))            # dry run writes only plan.json


def test_all_four_orientations(classifier):
    path = SAMPLES / "audited_financials_2081_82.pdf"
    if not path.exists():
        pytest.skip("benchmark sample not present")
    import pypdfium2 as pdfium

    page = pdfium.PdfDocument(path)[0]
    upright = Image.open(__import__("io").BytesIO(page.get_objects().__next__().get_data(decode_simple=True)))
    for angle, transpose in [(0, None), (90, Image.Transpose.ROTATE_270),
                             (180, Image.Transpose.ROTATE_180), (270, Image.Transpose.ROTATE_90)]:
        rotated = upright if transpose is None else upright.transpose(transpose)  # content turned clockwise
        result = classifier.predict(rotated)
        assert (result.angle, result.certain) == (angle, True)
        assert np.array_equal(np.asarray(correct_orientation(rotated, angle)), np.asarray(upright))


def test_blank_image_is_uncertain_and_left_alone(classifier):
    result = classifier.predict(Image.new("RGB", (1000, 1400), "white"))
    assert not result.certain


def test_pdf_rotate_flag_not_applied_twice(tmp_path, classifier):
    """Phase 1 applies /Rotate 90 (content now sideways); Phase 2 must turn it back exactly once."""
    path = SAMPLES / "audited_financials_2081_82.pdf"
    if not path.exists():
        pytest.skip("benchmark sample not present")
    upright = tmp_path / "upright.jpg"
    upright.write_bytes((lambda d: d)(  # a real upright scan page
        __import__("pypdfium2").PdfDocument(path)[0].get_objects().__next__().get_data(decode_simple=True)))
    pdf = fx.rotated_scan_pdf(tmp_path / "rot.pdf", upright)
    process_document(pdf, tmp_path / "out", document_id="rot")
    plan = run_extraction(tmp_path / "out" / "rot", SETTINGS, CONFIG, dry_run=True)
    page = plan["pages"][0]
    assert page["orientation_detected"] == 90 and page["orientation_correction"] == 90
    final = Image.open(tmp_path / "out" / "rot" / page["prepared_image"])
    assert np.array_equal(np.asarray(final.convert("RGB")), np.asarray(Image.open(upright).convert("RGB")))


# --------------------------------------------------------------------------- routing

TABLE_TEXT = "\n".join(f"Item {i} {i * 1000:,}.00 {i * 900:,}.00" for i in range(1, 15))
SPLIT_TEXT = "\n".join([f"Item {i}" for i in range(1, 15)] + [f"{i * 1000:,}.00 {i * 900:,}.00" for i in range(1, 15)])


@pytest.mark.parametrize("page_type,text,ink,expected", [
    ("digital", "Independent auditor's report. " * 10, 0.05, TEXT),     # narrative
    ("digital", TABLE_TEXT, 0.05, TEXT),                                # rows keep labels + 2 columns
    ("digital", SPLIT_TEXT, 0.05, IMAGE_TEXT),                          # labels and figures split
    ("digital", "", 0.03, IMAGE),                                       # vector-only content
    ("digital", "Page 2", 0.01, TEXT),                                  # short text, no graphics
    ("digital", "", 0.0, SKIP),                                         # genuinely blank
    ("scanned", "", 0.04, IMAGE),                                       # no text is NOT a reason to skip
    ("scanned", "", 0.0001, SKIP),                                      # blank scan
    ("scanned_ocr", "Revenue 12,500,000.00 " * 5, 0.05, IMAGE_OCR),
    ("scanned_ocr", "x", 0.05, IMAGE),
    ("mixed", "Commentary", 0.05, IMAGE_TEXT),
])
def test_routing(page_type, text, ink, expected):
    assert route_page({"page_type": page_type}, text, ink, CONFIG).kind == expected


def test_short_text_with_graphics_sends_image():
    page = {"page_type": "digital", "inspection": {"path_objects": 40, "image_coverage": 0.0}}
    assert route_page(page, "Revenue chart", 0.05, CONFIG).kind == IMAGE


# --------------------------------------------------------------------------- validation

@pytest.mark.parametrize("raw,value", [
    ("1,23,456.78", "123456.78"), ("(1,234)", "-1234"), ("-2,703,279.39", "-2703279.39"),
    ("Rs. 5,000", "5000"), ("0.00", "0.00"), ("१,२३४", "1234"), ("12%", "12"), ("1,234-", "-1234"),
])
def test_parse_amount(raw, value):
    from decimal import Decimal
    assert parse_amount(raw) == Decimal(value)


@pytest.mark.parametrize("raw", ["-", "Nil", "", "1,2,3", "12a"])
def test_parse_amount_rejects_non_numbers(raw):
    assert parse_amount(raw) is None


def test_values_parsed_and_statuses_kept():
    cells = [{"column_index": 0, "raw_text": "-", "status": "dash"}]
    result = validate_response(extraction_json(extra_cells=cells), "image", None, CONFIG)
    rows = result.data["tables"][0]["rows"]
    assert rows[0]["cells"][0]["value"] == 12_500_000.00
    assert rows[1]["cells"][0]["value"] == -8_200_000.00
    assert rows[4]["cells"][0] == {"column_index": 0, "raw_text": "-", "status": "dash", "value": None}


def test_unparseable_figure_marked_ambiguous():
    bad = [{"column_index": 0, "raw_text": "1,2O0", "status": "number"}]
    result = validate_response(extraction_json(extra_cells=bad), "image", None, CONFIG)
    assert result.data["tables"][0]["rows"][4]["cells"][0]["status"] == "ambiguous"
    assert any("could not be parsed" in w for w in result.warnings)


def test_text_route_detects_missing_and_invented_figures():
    text = "Revenue 12,500,000.00\nCost of sales (8,200,000.00)\nGross profit 4,300,000.00\nNet profit 2,703,279.39"
    assert validate_response(extraction_json(), "text", text, CONFIG).fallback_reason is None
    partial = extraction_json(amounts=("12,500,000.00",))
    assert "extracted" in validate_response(partial, "text", text, CONFIG).fallback_reason
    invented = extraction_json(amounts=("12,500,000.00", "(8,200,000.00)", "4,300,000.00", "9,999,999.99"))
    assert validate_response(invented, "text", text, CONFIG).fallback_reason


def test_schema_violation_is_an_error():
    result = validate_response('{"statement_type": "balance"}', "image", None, CONFIG)
    assert result.error.startswith("schema_validation_failed")


# --------------------------------------------------------------------------- pipeline (mocked Gemini)

def test_digital_document_text_route_and_outputs(digital_doc):
    client = FakeClient()
    doc = _run(digital_doc, client)
    assert doc["status"] == "completed"
    assert [p["route"] for p in doc["pages"]] == [TEXT, TEXT]
    assert all(not c["images"] for c in client.calls)                  # text only: no image tokens
    assert "Statement of Profit or Loss" in client.calls[0]["prompt"]
    assert not any(p["fallback_used"] for p in doc["pages"])
    page = json.loads((digital_doc / "extraction" / "page_01.json").read_text(encoding="utf-8"))
    assert page["usage"]["input_tokens"] == 1000 and page["usage"]["thinking_tokens"] == 50
    assert page["usage"]["estimated_cost_usd"] == pytest.approx((1000 * 0.30 + 350 * 2.50) / 1e6)
    table = doc["tables"][0]
    assert table["page_number"] == 1 and table["source_image"] == "images/page_01.png"
    assert doc["totals"]["this_run"]["api_calls"] == 2
    assert client.calls[0]["config"].response_json_schema["properties"]["tables"]
    assert client.calls[0]["config"].temperature == 0.0


def test_text_route_falls_back_to_image_once(digital_doc):
    client = FakeClient(script=[extraction_json(complete=False), extraction_json()])
    doc = _run(digital_doc, client, pages={1})
    page = json.loads((digital_doc / "extraction" / "page_01.json").read_text(encoding="utf-8"))
    assert page["status"] == "completed" and page["fallback_used"]
    assert page["fallback_reason"] == "model_reported_incomplete"
    assert [c["route"] for c in page["usage"]["calls"]] == [TEXT, IMAGE_TEXT]
    assert not client.calls[0]["images"] and client.calls[1]["images"]
    assert doc["totals"]["this_run"]["api_calls"] == 2


def test_rate_limits_retried_with_limit(digital_doc):
    import extraction.gemini as gemini

    sleeps = []
    client = FakeClient(script=[api_error(429), api_error(503), extraction_json(),
                                api_error(429), api_error(429), api_error(429)])
    original = gemini.GeminiExtractor.__init__

    def init(self, settings, client=None, sleep=None):
        original(self, settings, client=client, sleep=sleeps.append)

    gemini.GeminiExtractor.__init__ = init
    try:
        doc = _run(digital_doc, client)
    finally:
        gemini.GeminiExtractor.__init__ = original
    first, second = (json.loads((digital_doc / "extraction" / f"page_0{n}.json").read_text(encoding="utf-8"))
                     for n in (1, 2))
    assert first["status"] == "completed" and first["usage"]["retries"] == 2
    assert second["status"] == "failed" and second["error"]["code"] == "api_error"
    assert second["error"]["retries"] == 2                               # 3 attempts in total
    assert len(sleeps) == 4 and doc["status"] == "completed_with_errors"


def test_non_retryable_error_fails_page_but_continues(digital_doc):
    client = FakeClient(script=[api_error(400)])
    doc = _run(digital_doc, client)
    assert [p["status"] for p in doc["pages"]] == ["failed", "completed"]
    assert len(client.calls) == 2


def test_invalid_json_on_image_route_fails_cleanly(tmp_path, scan_jpeg):
    pdf = fx.mixed_pdf(tmp_path / "mixed.pdf", scan_jpeg)
    process_document(pdf, tmp_path / "out", document_id="m")
    client = FakeClient(script=["not json"])
    doc = _run(tmp_path / "out" / "m", client)
    assert doc["pages"][0]["route"] == IMAGE_TEXT
    assert doc["pages"][0]["status"] == "failed" and doc["pages"][0]["error"]["code"] == "invalid_response"
    assert len(client.calls) == 1                                        # image routes are not retried


def test_cache_reuse_and_invalidation(digital_doc):
    first = FakeClient()
    _run(digital_doc, first)
    second = FakeClient()
    doc = _run(digital_doc, second)
    assert not second.calls and doc["totals"]["reused_from_cache"] == 2
    assert doc["totals"]["this_run"]["api_calls"] == 0 and len(doc["tables"]) == 1
    other_model = GeminiSettings(api_key=None, model="gemini-other")
    third = FakeClient()
    run_extraction(digital_doc, other_model, CONFIG, client=third)
    assert len(third.calls) == 2                                         # model changed: re-extracted
    forced = FakeClient()
    run_extraction(digital_doc, other_model, CONFIG, client=forced, force=True)
    assert len(forced.calls) == 2


def test_scanned_pages_send_original_or_corrected_image(sample_doc):
    doc_dir, expected = sample_doc
    client = FakeClient()
    pages = {1} | set(expected)
    doc = _run(doc_dir, client, pages=pages)
    sent = {p["page_number"]: c for p, c in zip([p for p in doc["pages"] if p["page_number"] in pages], client.calls)}
    original = (doc_dir / "images" / "page_01.jpg").read_bytes()
    assert image_bytes(sent[1]["images"][0]) == original                 # untouched JPEG bytes
    assert sent[1]["images"][0].inline_data.mime_type == "image/jpeg"
    for n in expected:
        assert sent[n]["images"][0].inline_data.mime_type == "image/png"
        assert image_bytes(sent[n]["images"][0]) == (doc_dir / "prepared_images" / f"page_{n:02d}.png").read_bytes()
    assert all(p["route"] == IMAGE for p in doc["pages"] if p["page_number"] in pages)


def test_blank_page_skipped_without_api_call(tmp_path):
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "blank.pdf"
    c = canvas.Canvas(str(pdf))
    c.showPage()
    c.save()
    process_document(pdf, tmp_path / "out", document_id="b")
    client = FakeClient()
    doc = _run(tmp_path / "out" / "b", client)
    assert doc["pages"][0]["status"] == "skipped" and not client.calls


def test_missing_api_key_and_unknown_model(digital_doc):
    with pytest.raises(GeminiConfigError, match="GEMINI_API_KEY"):
        run_extraction(digital_doc, SETTINGS, CONFIG)
    with pytest.raises(GeminiConfigError, match="Cannot use model"):
        _run(digital_doc, FakeClient(model_error=api_error(404)))


def test_phase1_artifacts_preserved(digital_doc):
    def snapshot():
        return {str(p.relative_to(digital_doc)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in digital_doc.rglob("*") if p.is_file() and p.parts[-2] in ("images", "text", "digital")}
    before = snapshot()
    _run(digital_doc, FakeClient())
    assert snapshot() == before


def test_response_schema_required_fields_exist():
    """Every required field must be defined (a 'title' field was once stripped as metadata)."""
    from extraction.schema import response_json_schema

    def walk(node):
        if isinstance(node, dict):
            if "required" in node:
                assert set(node["required"]) <= set(node.get("properties", {})), node["required"]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    schema = response_json_schema()
    walk(schema)
    assert "title" in schema["properties"]["notes"]["items"]["properties"]
    assert "title" in schema["properties"]["tables"]["items"]["properties"]
    assert "$ref" not in json.dumps(schema)
