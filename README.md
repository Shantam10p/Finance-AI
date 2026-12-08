# Financial Document Processing — Phases 1 to 3 and the API

- **Phase 1 (ingestion, `ingestion/`, `main.py`):** validates a customer-submitted PDF,
  inspects and classifies every page, extracts the best available page image and any native
  text, measures basic image quality, and writes a manifest. It runs entirely locally, with no
  AI models, OCR or network calls.
- **Phase 2 (extraction, `extraction/`, `run_pipeline.py`):** corrects sideways and upside-down
  pages with a small local model, decides with fixed rules what each page needs, and extracts
  the financial data into schema-validated JSON for Phase 3 (Excel) with Gemini
  (`gemini-3.5-flash-lite`). See [Phase 2](#phase-2--financial-data-extraction).
- **Phase 3 (spreadsheet, `spreadsheet/`, `fill_spreadsheet.py`):** fills the bank's credit
  spreading template from the extracted figures, keeping every template formula, and adds a
  Sources sheet (where each number came from) and a Review sheet (checks and open items).
  See [Phase 3](#phase-3--filling-the-spreadsheet-template).
- **REST API (`api/`, `run_api.py`):** FastAPI service for client applications: upload several
  PDFs, run the extraction as a background job, download the filled spreadsheet.
  See [REST API](#rest-api).

## Run the complete pipeline

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`. Use a key from a **billing-enabled
   (paid) Google project**: on the free tier Google uses submitted content to improve its
   products, which is not acceptable for customer financial statements.
2. Run:

```bash
.venv\Scripts\python run_pipeline.py --input samples/audited_financials_2081_82.pdf --output output/
```

This runs Phase 1, then Phase 2, and writes `output/<document_id>/extraction/extracted_document.json`.
A repeat run reuses both the Phase 1 output and every unchanged page extraction.

Several documents for one customer (e.g. last year's audited statements and this year's
provisional ones) are processed together and merged into one case:

```bash
.venv\Scripts\python run_pipeline.py --input samples/audited_2081_82.pdf samples/provisional_2082_83.pdf --case rajshree
```

See [Several documents: cases](#several-documents-cases). Add `--spreadsheet` to also fill the
bank's template: `output/cases/<case>/<case>_spread.xlsx`.

## Install

Requires Python 3.10+ (developed and tested on 3.13, Windows 11).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt   # runtime: pypdfium2, Pillow, numpy (+ Phase 2: google-genai, onnxruntime, python-dotenv)
pip install -r requirements-dev.txt   # only for running the tests
```

pypdfium2 ships prebuilt PDFium binaries, so nothing else needs installing: no Poppler, QPDF
or Ghostscript.

## Usage

```bash
python main.py --input samples/audited_financials_2081_82.pdf --output output/
```

| option | default | meaning |
|---|---|---|
| `--input, -i` | required | PDF to process |
| `--output, -o` | `output` | output root folder |
| `--document-id` | `<file stem>_<sha256[:8]>` | name of the document folder |
| `--dpi` | `200` | render resolution for digital/mixed pages |
| `--no-verify` | off | skip the render comparison for embedded scans |
| `--overwrite` | off | replace an existing folder (only one with a `manifest.json` in it) |
| `--verbose, -v` | off | debug logging |

Exit codes: `0` completed, `1` completed with page errors, `2` document failed (with a clear
`ERROR [code]: message` on stderr).

As a library:

```python
from ingestion import process_document, PipelineConfig
manifest = process_document("statement.pdf", "output/", PipelineConfig(render_dpi=300))
```

All thresholds live in [ingestion/config.py](ingestion/config.py).

## Output

```text
output/<document_id>/
├── original.pdf        byte-identical copy of the input (verified by SHA-256)
├── images/page_01.jpg  original embedded JPEG (scans), or
│          page_02.png  lossless render (digital / mixed / fallback)
├── text/page_02.txt    only for pages with a text layer
└── manifest.json
```

Page numbers always match the source PDF. File names are zero-padded to at least two digits
(three for 100+ page documents).

### Manifest (per page)

| field | meaning |
|---|---|
| `page_type` | `digital`, `scanned`, `scanned_ocr`, `mixed` |
| `classification_reason` | short human-readable explanation of the decision |
| `image_source` | `embedded` (scan taken from the PDF) or `rendered` (PDFium render) |
| `original_bytes_preserved` | `true` when the `.jpg` is the untouched JPEG stream from the PDF |
| `width`, `height` | stored image size in pixels |
| `image_bbox_pt` | region of the PDF page (points, unrotated PDF coordinates) the image covers; use it to map pixels back to PDF coordinates |
| `estimated_dpi` | effective resolution of the *content*: scan DPI for scans (a render of a 77 DPI scan is still 77 DPI), render DPI for digital pages |
| `render_dpi` | render resolution, or `null` for embedded images |
| `has_text`, `text_source`, `text_reliability`, `text_file` | `native`/`high`, or `ocr_layer`/`low` for existing OCR text |
| `pdf_rotation`, `rotation_applied` | `/Rotate` value and rotation baked into the stored image |
| `quality` | `blur_score` (Laplacian variance), `brightness` (mean grey), `contrast` (grey std-dev), `dynamic_range` (99.5th − 0.5th percentile) |
| `warnings` | e.g. `low_resolution`, `very_low_resolution`, `possible_blur`, `low_contrast`, `too_dark`, `nearly_blank_or_washed_out`, `ocr_text_unreliable`, `embedded_image_rejected` |
| `inspection` | raw facts: text counts (visible/hidden), each image's pixel size, filters, placement, DPI, coverage; path/form/annotation counts |
| `extraction` | why a page was rendered (`render_reason`) and the embedded-image verification scores |
| `status`, `error` | per-page; one bad page never stops the document |

The document level records `file_hash` (SHA-256), size, PDF version, `status`
(`completed` / `completed_with_errors` / `failed`), `error {code, message}`, tool versions and
the full configuration used. Together these make every run reproducible and auditable.

## How it works

```
main.py                     CLI
ingestion/validation.py     existence, %PDF signature, SHA-256, open, password/corruption detection
ingestion/inspection.py     per-page facts: geometry, /Rotate, text (visible vs hidden), images, vectors
ingestion/classification.py page type from the inspection facts (pure function)
ingestion/images.py         embedded-image extraction with verification, or full-page rendering
ingestion/text.py           native text-layer extraction
ingestion/quality.py        quality metrics and warnings
ingestion/manifest.py       manifest structure, atomic write
ingestion/pipeline.py       orchestration and per-page error isolation
```

**Classification** looks at how much of the page images cover (the union of all image areas
on the visible page), not at whether any image exists. Logos, signatures and stamps on
digital pages therefore stay `digital`.

| condition | type |
|---|---|
| images cover ≥ 85 %, no text layer | `scanned` |
| images cover ≥ 85 %, ≥ 90 % of the text is invisible (render mode 3/7) or hidden under the image | `scanned_ocr` |
| images cover ≥ 85 %, visible native text drawn on top | `mixed` |
| text, images cover ≥ 25 % | `mixed` |
| text, images cover < 25 % | `digital` |
| no text, images cover ≥ 25 % (partial-page scan) | `scanned` |
| no text, no significant images (vector-only / blank) | `digital` (+ `no_text_layer` warning) |

**Embedded scan extraction.** A scan's embedded image is stored as-is only when all of these
hold:
- It is the page's only image.
- It covers the page and lies inside the crop box.
- It is drawn upright and unstretched.
- No visible text or vector graphics are drawn over it.

Wrapper filters such as FlateDecode around the JPEG are removed, which yields the original
JPEG bytes. The candidate is then checked against a 50 DPI render of the page. That catches
the things PDFium's API doesn't expose: clipping, soft masks, `/Decode` inversion and visible
annotations. If any check fails, the page is rendered instead and the reason is recorded.

Two details:
- Non-JPEG scans (CCITT, JBIG2, Flate) are decoded at native size and stored as lossless PNG.
- For pages with `/Rotate`, the decoded pixels are rotated by an exact multiple of 90° and
  stored as PNG, so the JPEG is never re-encoded.

**Rendering** uses 200 DPI for digital pages, as configured. Scanned pages that must be
rendered use the scan's native DPI, so nothing is upscaled. Mixed pages use the higher of the
two. Renders include annotations and form fields, and `/Rotate` is applied.

**Rotation:** only PDF-level `/Rotate` is applied. Content that is sideways inside the scan
itself, such as pages 7 and 12 of the benchmark, is left for Phase 2.

## Technology choices

| need | chosen | why |
|---|---|---|
| PDF parsing, password/corruption detection, object inspection, original image bytes, rendering, text | **pypdfium2** (PDFium, the engine in Chrome) | One library covers every PDF need, with no external binaries. It is robust on damaged files and exposes image filters, transforms and text render modes. |
| image I/O, rotation, resampling | **Pillow** | standard and already needed to write PNGs |
| quality metrics | **numpy** | The Laplacian-variance blur score is the same kernel as `cv2.Laplacian` in a few lines, so OpenCV isn't needed. |

Evaluated and not used in Phase 1:

- **pypdf:** pure Python and BSD-licensed. Its inspection overlaps pypdfium2, and it can't
  render, so a second parser adds nothing. It is used in the tests as an *independent*
  cross-check of page counts, text absence and original JPEG bytes.
- **Poppler / pdf2image:** GPL-licensed and needs external binaries on Windows. PDFium
  renders equally well.
- **PyMuPDF:** capable, but AGPL-3.0 unless a commercial licence is bought.
- **QPDF / pikepdf:** useful for repairing or rewriting PDFs. PDFium already opens
  moderately damaged files, and we never modify the PDF.
- **OpenCV:** a large binary used here for one metric. Reconsider it in Phase 2 for
  deskewing, orientation and denoising.
- **Docling (MIT):** strong for layout and table structure, but its standard pipeline brings
  PyTorch-based layout models and OCR engines. Its PDF backends themselves use
  pypdfium2/docling-parse and produce *rendered* page images rather than the original
  embedded scan bytes. It would add heavy dependencies without simplifying Phase 1, so
  re-evaluate it for Phase 2/3 (layout analysis and tables).

### Licences (runtime)

| package | licence |
|---|---|
| pypdfium2 | Apache-2.0 or BSD-3-Clause |
| PDFium (bundled binary) | BSD-3-Clause, plus bundled third-party code: FreeType (FTL, which requires an acknowledgement in product documentation), libjpeg-turbo (IJG/BSD), OpenJPEG (BSD-2), LittleCMS (MIT), libpng, libtiff, zlib, ICU, abseil (Apache-2.0). Full texts are in `.venv/Lib/site-packages/pypdfium2-*.dist-info/licenses/`. |
| Pillow | MIT-CMU |
| numpy | BSD-3-Clause (with 0BSD/MIT/Zlib/CC0 components) |

Test-only: pytest (MIT), reportlab (BSD), pypdf (BSD-3). No copyleft code is used at runtime.
All are commercially compatible. Have legal review the bundled notices before distribution.

## Tests

```bash
python -m pytest -q
```

There are 149 tests: 37 for Phase 1, 46 for the Gemini pipeline (`test_extraction.py`), 35
for fiscal years, units and multi-document cases (`test_case.py`), 13 for the spreadsheet
(`test_spreadsheet.py`), 15 for the REST API and test page (`test_api.py`) and 3 for the benchmark scorer
(`test_benchmark.py`). Synthetic fixtures are generated on the
fly, and the benchmark samples in `samples/` are processed by the full pipeline and
cross-checked with pypdf. Phase 2 tests use a fake Gemini client, so nothing is sent to an
external API.

| acceptance criterion | covered by |
|---|---|
| 1. 20-page sample → exactly 20 images | `test_samples::test_exact_page_image_count` |
| 2. original visual content and quality | `test_images_are_original_jpeg_bytes` (byte-identical to the PDF's JPEG streams), `test_embedded_image_matches_full_render` |
| 3. pages correctly classified | `test_all_pages_classified_scanned`, plus every type in `test_pages.py` |
| 4. accurate manifest metadata | `test_manifest_metadata_accurate` (sizes, DPI from the content-stream placement, rotation, hash) |
| 5. digital PDF → images + text | `test_pages::test_digital_pdf` |
| 6. password-protected / corrupted → clear errors | `test_validation.py` |
| 7. page numbering preserved | `test_original_numbering_preserved` |
| 8. multi-image pages lose no content | `test_scan_split_into_strips`, `test_image_inside_form_xobject` |
| 9. original PDF unchanged | `test_original_pdf_unchanged` (source hash before/after, `original.pdf` identical) |
| 10. local, no paid APIs | by construction: no network code, and the only runtime dependencies are the three above |

## Benchmark results

| sample | pages | classification | images | effective DPI | time |
|---|---|---|---|---|---|
| `audited_financials_2081_82.pdf` (NAPS2 scan) | 20 | 20 scanned | 20 original JPEGs, 1080×1535 | 131 → `low_resolution` | ~2.3 s |
| `audit_report_81_82.pdf` (iLovePDF, Flate-wrapped JPEGs, side margins) | 18 | 18 scanned | 18 original JPEGs (16 × 600×900, 1118×1600, 1080×1600) | 77 on 16 pages → `very_low_resolution`; 137 on 2 | ~1.6 s |

## Known limitations and risks

- **Low-resolution scans.** The second sample is 77 DPI. Small numbers in dense tables may
  be hard to OCR reliably in Phase 2, and the manifest flags these pages. Requesting better
  scans from customers may beat any software fix.
- **Thresholds are heuristics** calibrated on two documents (coverage 85 %/25 %, blur 100,
  dynamic range 100, verification tolerances). Re-calibrate them as more real bank documents
  arrive. All of them are in `config.py`.
- **`scanned_ocr` detection** relies on the OCR layer being invisible text or text hidden
  under the image. An OCR layer drawn visibly on top of a scan is classified `mixed`, which
  is still handled safely: the page is rendered and its text extracted.
- **The blur score depends on resolution and content.** Treat it as relative within a
  document, not as an absolute standard.
- **Sideways content inside scans** is not detected. That is Phase 2 by design.
- **pdfium is not thread-safe.** For parallelism, process documents in separate processes,
  not threads.
- **Damaged PDFs.** PDFium rebuilds a broken cross-reference table: a benchmark file with a
  corrupted `startxref` offset processed normally. Truncated files (the benchmark cut to 60 %
  and to 3 KB) fail cleanly with `corrupted_pdf` and still get a `failed` manifest. A file
  that opens but lacks its final `%%EOF` gets a `missing_eof_marker` warning.

---

# Phase 2 — Financial data extraction

Phase 2 reads an existing Phase 1 folder and never modifies any Phase 1 artifact.

```
images/ + text/ + manifest.json
   │
   ├─ 1. ORIENTATION  PP-LCNet_x1_0_doc_ori (ONNX, local) ─ sideways/upside-down → prepared_images/page_NN.png
   ├─ 2. ROUTING      fixed Python rules on Phase 1 metadata → skip | text | image | image+text | image+ocr_hint
   ├─ 3. CACHE        same inputs + model + prompt + schema → reuse earlier result, no API call
   ├─ 4. GEMINI       google-genai, structured JSON output, temperature 0, ≤3 attempts on 408/429/5xx
   ├─ 5. VALIDATE     Pydantic schema; figures parsed by our code; text-only results checked against the text
   │                  → failed text-only result: ONE retry with the image
   └─ 6. OUTPUT       extraction/page_NN.json + extraction/extracted_document.json
```

## Commands

```bash
# Phase 1 + Phase 2
python run_pipeline.py --input statement.pdf --output output/

# Phase 2 only, on an existing Phase 1 folder
python run_pipeline.py --document-dir output/<document_id>

# Orientation + routing only. Nothing is sent to Gemini; writes extraction/plan.json
python run_pipeline.py --document-dir output/<document_id> --dry-run

# Selected pages / ignore the cache
python run_pipeline.py --document-dir output/<document_id> --pages 7,12 --force

# Several documents of one customer, merged into output/cases/<case>/case.json
python run_pipeline.py --input audited.pdf provisional.pdf --case <case>
python run_pipeline.py --document-dir output/<doc_a> output/<doc_b> --case <case>
```

Before extracting anything, the pipeline checks that the configured model is available to
the key (`models.get`, which uses no tokens). A missing key, a rejected key or an unknown
model stops with a clear message and exit code 2.

## Orientation

- **Model.** PaddlePaddle's standalone document orientation classifier, from its official ONNX
  export (Apache-2.0, 6.8 MB, in `models/`). It is run with onnxruntime, so orientation does
  not need PaddlePaddle. If the model file is
  missing it is downloaded from a pinned URL and its SHA-256 is checked.
- **Robustness.** Each page is classified at all four 90° rotations, and the aligned
  probabilities are averaged.
- **Certainty.** A page is corrected only when the average confidence is at least 0.60 and
  its lead over the runner-up is at least 0.30. Otherwise the original image is used and the
  page gets an `orientation_uncertain` warning.
- **Lossless correction.** Corrections are exact 90° pixel rotations saved as PNG. JPEGs are
  never recompressed, and pages that are already upright keep their original JPEG bytes,
  which are what Gemini receives.
- **No double rotation.** Phase 1 images already have the PDF `/Rotate` flag applied; Phase 2
  only adds the content-based correction, and `pdf_rotation_already_applied` is recorded
  next to it.

**Benchmark result:** all 5 sideways pages are corrected, and none of the other 33 pages is
changed.

| sample | corrected pages |
|---|---|
| sample 1 (`audited_financials_2081_82.pdf`) | 7 and 12 (90°) |
| sample 2 (`audit_report_81_82.pdf`) | 6, 7 and 14 (270°) |

The lowest-confidence correct call scored 0.68.

## Routing rules (no LLM)

| Phase 1 type | condition | route |
|---|---|---|
| any | no text and < 0.05 % dark pixels | **skip** (blank) |
| digital | narrative (< 6 figures) or table rows keep labels and a consistent column count | **text** |
| digital | figures split from labels (> 20 % of figure lines unlabelled) or inconsistent columns | **image+text** |
| digital | no text, or < 40 characters with vector graphics or images | **image** |
| scanned | — | **image** |
| scanned_ocr | OCR layer ≥ 50 characters | **image+ocr_hint** (the OCR text is labelled unreliable; the image is authoritative) |
| mixed | — | **image+text** |

Pages are never skipped just for lacking text: a scan with ink is always sent.

**Text-only fallback.** A text-only result is retried once with the page image if any of
these is true:
- it fails schema validation;
- the model reports `content_complete: false`;
- fewer than 80 % of the text layer's figures were extracted;
- more than 10 % of the extracted figures do not appear in the text.

## Extracted data

`schema.py` defines a single Pydantic model. It is sent to Gemini as the response JSON
Schema and is also used to validate each answer.

- **Per page:** statement type, title, statement basis (audited, provisional, unaudited,
  projected, or unknown when the page does not say), consolidated or not, company name and
  details, reporting periods, currency, unit, tables, notes, issues, and `content_complete`.
- **Tables:** note number, columns (the header as printed, plus its period) and rows
  (label, note reference, and type: heading, line item, subtotal or total), with one cell
  per column.
- **Cells:** each holds `raw_text` exactly as printed and a `status`: `number`, `zero`,
  `dash`, `blank`, `text`, `unreadable`, `ambiguous` or `missing`.

The model never calculates. `value` is parsed by `validation.parse_amount` from the printed
text, and the parser handles:
- `1,23,456.78` grouping;
- `(1,234)`, `-1,234` and `1,234-` as negatives;
- currency markers, a trailing `%`, and Devanagari digits.

A figure that can't be parsed is downgraded to `ambiguous` and reported, never guessed.

**Traceability.** In `extracted_document.json`:
- every table carries `page_number` and `source_image`;
- every note and issue carries `page_number`;
- companies and reporting periods list the pages they appear on.

Each `extraction/page_NN.json` holds the full record for its page:
- route and reason, fallback used or not, orientation details;
- the input files with their hashes;
- model, prompt and schema versions, and the cache key;
- token usage per call (input, output, thinking), retries and estimated cost;
- warnings, status, and the extracted data.

## Cost and reuse

**Cost estimate.** input tokens × $0.30 + (output + thinking tokens) × $2.50, per 1M tokens.
These are Google's paid Standard rates for `gemini-3.5-flash-lite` (Dec 2026); they can be
overridden in `.env`.

**Totals.** `extracted_document.json` adds up this run's API calls, retries, tokens and cost.

**Reuse.** A page is not re-sent when its cache key is unchanged. The key is a hash of the
model, the prompt fingerprint, the schema fingerprint, the route, the image bytes, the text,
and the thinking and media-resolution settings. `--force` overrides this.

## Privacy

- Logs contain page numbers, routes, statuses, token counts and HTTP status codes only.
  They contain no document text, figures or API key.
- API error bodies are not logged, because they can echo request content.
- `.env`, `output/` and `samples/` are in `.gitignore`.
- `--dry-run` checks everything except the API call.

## Fiscal years, units and the document profile

The model copies periods and units exactly as printed. Our own code (`periods.py`) then
normalises them; the model never converts anything:

- **Fiscal year.** Every column gets a `fiscal_year` such as `2081/82` (Nepal's year runs
  from 1 Shrawan to the end of Ashadh). It reads "F.Y. 2082-83", "32 Ashadh 2082",
  "3/31/2081" (month 3 = Ashadh), "31/03/2081" and "16 July 2025". "1 Shrawan 2082" is an
  opening balance, so it maps to the closing year 2081/82. A numeric date whose day/month
  order changes the year, or a header like "Current Year", gets `null`: it is never guessed.
  Note tables whose columns are asset classes take the year from the row label instead
  (`fiscal_year_from: "row_label"`).
- **Units.** "Amount in NPR" → ×1, "Rs. '000" → ×1,000, lakh, crore and million are
  recognised. A table without its own unit uses the page's, then the document's. If no
  unit is printed anywhere, ×1 is assumed and the profile says so (`unit_assumed`).
- **Note numbers.** Taken from the model, or parsed from a note's title ("22. Trade
  Payables" → `22`), so line items can be joined to their notes by `note_ref`.

`extracted_document.json` has a **`document_profile`**: company name (and a comparison key
that ignores spelling and "Pvt. Ltd."), statement basis, consolidated, currency, unit,
fiscal years and the current year, plus warnings (mixed basis, several units or company
names).

It also has a flat **`cells`** list, one entry per table cell, ready for the spreadsheet
phase: page, table, note number, statement type, row label, note reference, row type,
column header, period, `fiscal_year`, `raw_text`, status, parsed `value`, `unit_multiplier`,
`amount` (value × unit, in currency units), `needs_review` (status `ambiguous`,
`unreadable` or `missing`) and source image. `totals.cells_needing_review` counts the
flagged cells.

## Several documents: cases

A customer's figures often come from several documents: last year's audited statements,
this year's provisional statements, projections. Give them together and they are merged
into `output/cases/<case_id>/case.json` (`extraction/case.py`, no model involved):

- **Each document** is ingested and extracted on its own, with its own folder and cache, so
  adding a document never re-bills the others.
- **Each fiscal year gets one source document**, chosen in this order: audited over
  provisional or unaudited over projected; a document's own current year over another
  document's comparative column; the newer document; the order given. The other documents
  covering that year are listed as alternatives.
- **Conflicts.** Where two documents give the same year, the same statement and the same row
  label, their amounts are compared; differences over 1 rupee are listed with both pages.
  Example: a provisional report's comparative column often reclassifies last year's audited
  figures.
- **Checks.** Different company names (ignoring spelling and legal suffixes), different
  currencies, an unstated statement basis or no fiscal year all become warnings, and the
  case status is then `needs_review`.
- **`cells`** holds every cell of every document, each with its `document_id`, statement
  basis and `selected` (true when its document is the chosen source for its year).

## Benchmark

```bash
python benchmark/run_benchmark.py -d output/sample1          # score existing results (no API call)
python benchmark/run_benchmark.py -d output/sample1 --run    # extract the 6 ground-truth pages first (~$0.06)
```

**Ground truth.** `benchmark/ground_truth/audited_financials_2081_82.json` covers pages 4,
5, 6, 7, 11 and 14 of `audited_financials_2081_82.pdf`:
- the dense tables: balance sheet, P&L, cash flow, changes in equity, the PPE schedule, and notes 22–25;
- 9 tables, 402 cells and 97 figures, with every printed dash and blank recorded.

It was transcribed by Claude from the page images, and all 16 printed totals tie
arithmetically. **Status: pending human verification.** Scores are only as good as this
file. The ground truth and the results are git-ignored because they contain the document's
figures.

**Scoring.** Rows are aligned by label in order, and columns are mapped by where the figures
sit, so a split table or an extra "Notes" column is not penalised. A figure counts only if
it is identical, digit for digit with sign, at the right row and column.

Results (`gemini-3.5-flash-lite`, default thinking and media settings):

| metric | result |
|---|---|
| figures exact at right row and column | **96/96** |
| wrong, missing or spurious figures | 0 |
| negatives (parentheses) exact | 7/7 |
| years in headers and labels preserved | 29/29 |
| dashes correct | 231/238 (7 reported as blank) |
| blanks correct | 34/67 (26 empty cells reported as `_` dashes) |
| all cells correct (status + value) | 90.0 % |
| rows aligned / tables with the right column count | 99.3 % / 9 of 9 |
| tokens in / out | 9,270 / 23,950 (about 1,545 / 3,990 per page; no thinking tokens) |
| cost | $0.063 ($0.0104 per page) |
| time | 11.6 s per page |

Every figure was exact, including decimals, parentheses, Nepali-calendar years and the
77-DPI pages. The one weakness is **dash versus blank**: on pages 7 and 11 Gemini wrote `_`
dashes into cells that are visibly empty. For a credit spread, nil and not-presented mean
the same thing, so the impact is low. Output tokens (the JSON) are about 95 % of the cost.

### Alternatives evaluated (not kept)

Two other designs were built and scored on the same ground truth, then removed to keep one
code path. Their code is in the git history (commit `bc6d1d2`).

| | Gemini (kept) | local: PaddleOCR PP-StructureV3 | hybrid: local first, Gemini where needed |
|---|---|---|---|
| figures exact | 96/96 | 96/96 | 96/96 |
| dashes correct | **231/238** | 168/238 | 205/238 |
| blanks correct | 34/67 | **57/67** | 34/67 |
| all cells correct | **90.0 %** | 80.1 % | 83.6 % |
| cost per page | $0.0104 | $0 | $0.0105 |
| time per page | **11.6 s** | tens of seconds to minutes | 114.9 s |
| install | — | ~1.5 GB packages + 0.6 GB models | as local |

- **Local** was free and kept the document on the machine, but it dropped most printed dashes
  and was far slower on CPU.
- **Hybrid** saved nothing here. Its quality gate sent 5 of 6 scanned pages to the same image
  call Gemini makes, and on the one page sent as OCR text the cost was unchanged, because
  output tokens, not input, drive cost.
- **Model choice.** At $0.30 / $2.50 per 1M tokens, `gemini-3.5-flash-lite` is the best price
  for this accuracy. `gemini-3.1-flash-lite` is slightly cheaper but retires on 7 May 2027;
  2.5 Flash-Lite is legacy; 3.8 Flash costs 1.5–3× more with no figure errors left to fix.
  Batch or Flex processing would halve the cost where results are not needed at once.

## Phase 2 and 3 dependencies and licences

| package | licence |
|---|---|
| google-genai (official Gemini SDK) | Apache-2.0 |
| openpyxl (Phase 3, spreadsheet) | MIT |
| onnxruntime | MIT |
| python-dotenv | BSD-3-Clause |
| pydantic (installed by google-genai) | MIT |
| PP-LCNet_x1_0_doc_ori model weights | Apache-2.0 |
| fastapi, starlette (API) | MIT |
| uvicorn (API server) | BSD-3-Clause |
| python-multipart (API uploads) | Apache-2.0 |

## Phase 2 status and limitations

- **Live API: tested on 6 pages only** (to limit cost, $0.07 in total). The first live call
  exposed a schema bug that the mocked tests could not catch: a field named `title` was
  stripped as JSON-Schema metadata, so the API rejected the schema with HTTP 400. It is fixed
  and covered by a test. A full-document run has not been done yet.
- **Optional settings.** `GEMINI_THINKING_LEVEL` and `GEMINI_MEDIA_RESOLUTION` are left at
  the model's defaults. For dense, small-print tables, `MEDIA_RESOLUTION_HIGH` may improve
  accuracy at a higher cost per image. Compare both with `run_benchmark.py --run --force`.
- **No live check on low-resolution scans.** Many pages are only 77 DPI. Inspect the
  `issues`, `ambiguous` and `unreadable` cells on the first live run.
- **Routing thresholds are heuristics.** They come from the two scanned benchmarks and
  synthetic digital pages, and should be re-tuned on real digital bank documents.
- **Sequential processing.** Pages are processed one at a time, which keeps rate limits
  simple. Parallel calls are an easy later optimisation.

---

# Phase 3 — Filling the spreadsheet template

```bash
# Everything: extract both documents, merge them, fill the template
python run_pipeline.py --input audited.pdf provisional.pdf --case <case> --spreadsheet

# Re-fill from an existing case (no API calls; use after editing spreadsheet/mapping.toml)
python fill_spreadsheet.py --case output/cases/<case>/case.json
```

Output: `output/cases/<case>/<case>_spread.xlsx`, plus `<case>_spread.json` with the same
checks and open items for programs.

**The template.** `templates/credit_spread_template.xlsx` is the bank's workbook with only
its labels and formulas: no customer figures, names or projections. It was built from a
filled copy with `python fill_spreadsheet.py --make-master <filled copy>.xlsx`, which clears
typed figures, analysts' own formulas (projections such as `=O8+O8*15%`, hand arithmetic such
as `=158638-97125`) and the customer name, and keeps every template formula. Rebuild it the
same way if the bank changes the template.

**What gets filled, and what calculates itself.** Each cell is classified on its own, because
the template mixes both kinds in one row:

| | examples | the fill |
|---|---|---|
| template formula | Net Sales, Total Operating Expenses, Total Assets, Profit After Tax, the whole Cash Flow, Ratios and Summary sheets | never written; Excel calculates it when the file opens |
| first-year-only input | Retained Earnings: typed in the first column; later columns are the template's roll-forward (previous + profit for the year) | written in the first column only; later years are checked against the document |
| input | Gross Sales, Cost of Material, Depreciation, Trade Debtors, Land, Term Loans, ... | written |
| "other" rows | unlabelled rows summed into Other Non Current Assets, Other Long Term Loans, Other Longterm Ops. Liabilities | written with the printed label |

A row is a formula row when most of its year columns hold formulas that refer to other cells.
The writer also refuses to overwrite any formula, so a wrong rule cannot break the workbook.

**Columns.** One column per fiscal year, oldest first (C, E, G, ...), each from the source
document the case selected for that year, with its basis ("Audited", "Provisional", ...) and
"FY 2081/82" in the header rows. Years whose source has no statement figures (e.g. an empty
comparative column) are left out. The cover sheet gets the customer, consolidation, currency
and "000s".

**Placement rules** (`spreadsheet/mapping.toml`, editable without code):
- Each balance-sheet and profit-and-loss line item of the selected document is matched by its
  printed label to one template row (regular expressions on the normalised label). Several
  lines can add into one row (administrative + other expenses; current + deferred tax).
- Balance-sheet lines match only rules on their own side, so "Deposits" is an asset above the
  total-assets line and a liability below it.
- `expand`: a combined line (e.g. "Loans and borrowings") is replaced by its note's lines
  (hire purchase -> Term Loans, permanent working capital loan -> Working Capital Term Loan),
  but only when the note ties to the line and every note line has a rule.
- Fixed assets: cost by asset class and accumulated depreciation come from the property,
  plant and equipment note, used only when cost less depreciation ties to the balance sheet.
  Without such a note the net amount is entered in one row and flagged.
- Profit-and-loss costs are entered positive (the template subtracts them); a cost printed
  in brackets is converted and noted.
- Opening reserves and similar appropriation lines are ignored on purpose and listed.
- A line no rule matches is listed on the Review sheet, never dropped.
- Rules marked `DECIDE` follow the analyst's sample workbook and should be confirmed by the
  credit team (e.g. distribution costs as direct costs, advances to suppliers in trade
  debtors, deferred tax liability under Payables/Provisions).

**Units and rounding.** Amounts are printed figures x the stated unit, divided by 1,000 for
the template. `rounding = "none"` (default) keeps exact thousands, so totals match the
document exactly and cells still display whole numbers; `"line"` rounds each cell like a
manual entry.

**Checks.** After filling, the template's own formulas are calculated (`formula.py`, which
handles + - * /, cell references and SUM; anything else is reported as not evaluated) and
compared with the printed totals: the balance sheet must balance, and total assets, total
equity and liabilities, total equity, revenue, profit before and after tax and the
retained-earnings roll-forward must match the document. Results are on the Review sheet.

**Sources sheet.** One row per placed figure: cell, template row, value, document, page,
printed label, printed figure and the rule used. **Review sheet:** checks, the columns and
their sources, lines not placed, figures that differ between documents, cells the extraction
marked ambiguous/unreadable/missing, assumptions, and lines deliberately not used. Filled cells
are tinted light yellow.

**Result on the sample.** Filled from the audited report's extracted pages, the FY 2081/82
column matches 26 of the analyst's 27 typed figures within 1 (thousand), and every check
passes. The difference is accumulated depreciation: 410.5 from the fixed-asset note (which
ties to net PPE) against 413 typed by the analyst, who used the P&L charge including
software amortisation.

**Library.** openpyxl (MIT) edits the template in place without Excel. It does not calculate
formulas; the workbook is flagged to recalculate fully when opened.

---

# REST API

A FastAPI service over the three phases, for client applications.

```bash
# .env: API_KEYS=<one or more keys, comma-separated> (and GEMINI_API_KEY for the extraction)
python run_api.py                         # http://127.0.0.1:8100 (stops with a message if the port is taken)
python run_api.py --host 0.0.0.0 --port 8080
```

Interactive documentation: `/docs` (Swagger UI) and `/redoc`; the OpenAPI document is at
`/openapi.json`, from which client SDKs can be generated.

**Local testing:** with no `API_KEYS` set, `python run_api.py` runs without authentication on
this machine only (127.0.0.1); on any other host keys are required.

**Test page:** open `http://127.0.0.1:8100/` (it redirects to `/ui/`), drop in the PDFs and press
*Process documents* (the page asks for an API key only when the server requires one). A progress bar shows each step as it happens (upload,
"Reading page 4 of 11 · provisional.pdf", combining the years, filling the spreadsheet), then
a summary and the spreadsheet download. It is a static page in `frontend/` with no build step;
turn it off with `API_UI_ENABLED=false`.

## Flow

```bash
KEY="X-API-Key: <key>"

# 1. Ingest: upload all of a customer's PDFs in one request (Phase 1, answered when done)
curl -H "$KEY" -F files=@audited_2081_82.pdf -F files=@provisional_2082_83.pdf \
     http://127.0.0.1:8100/v1/ingestions                     # -> 201 {"ingestion_id": "ing_...", "documents": [...]}

# 2. Extract: one job extracts every document, merges them into one case and fills the template
curl -H "$KEY" -H "Content-Type: application/json" -d '{"ingestion_id": "ing_..."}' \
     http://127.0.0.1:8100/v1/extractions                    # -> 202 {"extraction_id": "ext_...", "status": "queued"}

# 3. Poll until status is "succeeded" or "failed" (Retry-After suggests the interval)
curl -H "$KEY" http://127.0.0.1:8100/v1/extractions/ext_...

# 4. Download the filled spreadsheet
curl -H "$KEY" -o spread.xlsx http://127.0.0.1:8100/v1/extractions/ext_.../spreadsheet
```

Steps 1 and 2 can be one call: add `-F extract=true` to the upload.

## Endpoints

| method and path | what it does |
|---|---|
| `POST /v1/ingestions` | Upload one or more PDFs (multipart field `files`). Each is checked (PDF signature, size, readable, not encrypted) and ingested. All or nothing: if any file is rejected, the answer is 422 listing each file's reason. The same file uploaded again is the same document (`duplicate: true`), not reprocessed. Optional form fields: `extract=true` starts the extraction, `dry_run=true` plans it without calling the model. |
| `GET /v1/ingestions/{id}` | The ingestion, its documents and its extraction job. |
| `POST /v1/extractions` | Start a job (202) for `{"ingestion_id": ...}` or `{"document_ids": [...]}`. Options: `force` (ignore cached pages, costs money), `dry_run` (no model calls), `pages` (one document only). |
| `GET /v1/extractions/{id}` | Status (`queued`, `running`, `succeeded`, `failed`), stage, progress (`percent`, a plain-language `message` such as "Reading page 4 of 11 (document 2 of 2)", page and document counts), the result summary (fiscal years and their source documents, conflicts, warnings, spreadsheet checks, estimated cost) or the error. |
| `GET /v1/extractions` | Jobs, newest first; filter with `status`; paged with `limit` and `offset`. |
| `GET /v1/extractions/{id}/spreadsheet` | The filled `.xlsx` (template + Sources + Review sheets). 409 until the job has succeeded. |
| `GET /v1/extractions/{id}/report` | The Review sheet as JSON: checks of template totals against printed totals, lines not placed, conflicts between documents, notes. |
| `GET /v1/extractions/{id}/cells` | Every extracted cell with page, row, column, printed text, value, amount and fiscal year. Filters: `document_id`, `fiscal_year`, `statement_type`, `needs_review`, `selected`; paged. |
| `GET /v1/documents`, `GET /v1/documents/{id}` | Ingested documents and their latest extraction. |
| `DELETE /v1/documents/{id}` | Delete a document's PDF, images and extraction (409 while a job uses it). |
| `GET /healthz`, `GET /readyz` | Liveness; readiness (data folder writable, template and orientation model present, Gemini key set; never the key itself). No key needed. |

## Conventions

- **Authentication:** the `X-API-Key` header, compared in constant time against `API_KEYS`.
  The server refuses to start with no keys unless `API_AUTH_DISABLED=true` (local use only).
- **Errors:** `application/problem+json` (RFC 9457) with `status`, `detail`, a stable `code`
  (e.g. `unsupported_media_type`, `file_too_large`, `documents_rejected`, `document_not_found`,
  `result_not_ready`) and `request_id`. Unexpected errors return a generic message; the detail
  is in the server log under the same request id.
- **Request ids:** every response carries `X-Request-ID` (the client's own, if it sent one).
- **Identifiers are opaque** (`doc_` + SHA-256 prefix, `ing_`/`ext_` + random), so customer names
  never appear in URLs or access logs. Client file names are kept in the manifest only.
- **Jobs** run in a thread pool (`API_WORKERS`). Their state is written to disk after every
  step; jobs unfinished at a restart are marked `failed` with code `interrupted` and can be
  submitted again: finished pages come from the cache, so a resubmission costs nothing extra.
  Two jobs never extract the same document at the same time.
- **Responses under `/v1` are `Cache-Control: no-store`.** Uploads are limited per file
  (`API_MAX_UPLOAD_MB`) and per request (`API_MAX_FILES`).

Data lives under `API_DATA_DIR` (default `output/api/`, git-ignored): `documents/<id>/` (Phase 1
and 2 output), `ingestions/`, `extractions/<id>/` (job, case and spreadsheet).

## Production notes

- Run one server process (`run_api.py` does): jobs and their locks live in that process.
  Scaling out needs a shared job queue and storage (e.g. Redis or a database plus object storage).
- Put it behind a TLS-terminating reverse proxy; the API itself serves plain HTTP.
- Not included yet: rate limiting, per-client keys with scopes, retention and deletion schedules
  for stored documents, and uploading a different template per request.
