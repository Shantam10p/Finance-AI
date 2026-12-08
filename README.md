# Financial Document Processing — Phases 1 and 2

- **Phase 1 (ingestion, `ingestion/`, `main.py`):** validates a customer-submitted PDF,
  inspects and classifies every page, extracts the best available page image and any native
  text, measures basic image quality, and writes a manifest. It runs entirely locally, with no
  AI models, OCR or network calls.
- **Phase 2 (extraction, `extraction/`, `run_pipeline.py`):** corrects sideways and upside-down
  pages with a small local model, decides with fixed rules what each page needs, and extracts
  the financial data into schema-validated JSON for Phase 3 (Excel). Three interchangeable
  modes: `gemini` (Gemini for every page), `local` (PaddleOCR PP-StructureV3 only, offline,
  no API) and `hybrid` (local first, Gemini where fixed rules say it is needed). See
  [Phase 2](#phase-2--financial-data-extraction) and [Extraction modes](#extraction-modes-gemini--local--hybrid).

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

Add `--mode local` (no API key needed) or `--mode hybrid`, or set `EXTRACTION_MODE` in `.env`.
Results then go to `extraction_local/` or `extraction_hybrid/`, so the modes can be compared.

## Install

Requires Python 3.10+ (developed and tested on 3.13, Windows 11).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt   # runtime: pypdfium2, Pillow, numpy (+ Phase 2: google-genai, onnxruntime, python-dotenv)
pip install -r requirements-dev.txt   # only for running the tests
pip install -r requirements-local.txt # only for local / hybrid mode (PaddleOCR, ~1.5 GB)
python -m extraction.local_ocr --download   # one-time model download (~0.6 GB); then offline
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

There are 117 tests: 37 for Phase 1, 46 for the Gemini pipeline (`test_extraction.py`) and
34 for local/hybrid modes and the benchmark scorer (`test_local_hybrid.py`). Synthetic fixtures
are generated on the fly, and the benchmark samples in `samples/` are processed by the full
pipeline and cross-checked with pypdf. Phase 2 tests use a fake Gemini client and a fake
PaddleOCR engine, so nothing is sent to an external API and Paddle is not needed to run them.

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
```

Before extracting anything, the pipeline checks that the configured model is available to
the key (`models.get`, which uses no tokens). A missing key, a rejected key or an unknown
model stops with a clear message and exit code 2.

## Orientation

- **Model.** PaddlePaddle's standalone document orientation classifier, from its official ONNX
  export (Apache-2.0, 6.8 MB, in `models/`). It is run with onnxruntime, so orientation does
  not need PaddlePaddle (only the optional local/hybrid modes do). If the model file is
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

- **Per page:** statement type, title, company name and details, reporting periods,
  currency, unit, tables, notes, issues, and `content_complete`.
- **Tables:** columns (the header as printed, plus its period) and rows (label, note
  reference, and type: heading, line item, subtotal or total), with one cell per column.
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

## Extraction modes (gemini | local | hybrid)

| mode | what reads the page | leaves the machine | output folder |
|---|---|---|---|
| `gemini` (default) | Gemini, every non-blank page (the pipeline above) | page image or text | `extraction/` |
| `local` | PaddleOCR PP-StructureV3 only | nothing | `extraction_local/` |
| `hybrid` | native text or PaddleOCR first; Gemini only where the rules below require | only those pages | `extraction_hybrid/` |

Choose with `--mode` or `EXTRACTION_MODE` in `.env`. All three write the same page and
document format, so they can be compared on one document.

```bash
python run_pipeline.py -d output/<document_id> --mode local            # offline, no key
python run_pipeline.py -d output/<document_id> --mode hybrid --dry-run # shows which pages would go to Gemini (runs local OCR, no API)
python run_pipeline.py -d output/<document_id> --mode hybrid
```

### Local mode (PaddleOCR PP-StructureV3)

- **Input.** The *prepared* page image: the Phase 1 image, or the orientation-corrected PNG.
  PP-StructureV3's own document-orientation, unwarping, text-line-orientation and
  table-orientation classifiers are switched off, so orientation is corrected exactly once,
  by `orientation.py`. (Its table-orientation classifier turned an upright table on page 14
  of the sample upside down.)
- **Models.** PP-DocLayout_plus-L (layout), PP-OCRv5_server_det (text detection),
  en_PP-OCRv5_mobile_rec (text recognition), SLANeXt / SLANet_plus and RT-DETR-L cell
  detectors (table structure). The default multilingual `PP-OCRv5_server_rec` took about 3 s
  per text line on this CPU (about 300 s per page). The English mobile recogniser takes
  0.06 s per line and read these statements as well or better. Override with
  `LOCAL_OCR_DET_MODEL` / `LOCAL_OCR_REC_MODEL` (for example a Devanagari model for Nepali text).
- **Cache.** Results are cached in `ocr/page_NN.json`, keyed on the image hash, the model
  settings and the package versions. Local and hybrid mode share the cache.
- **Conversion** (`ocr_convert.py`, pure Python) turns tables into rows and cells in the
  common schema. Each cell keeps:
  - `raw_text` exactly as read, plus its status and parsed `value`;
  - its `bbox` (pixels in the prepared image) and the OCR `confidence`.

  The first column becomes the row label. A column headed "Notes" becomes `note_ref`.
  Printed titles directly above a table become its title. Other text blocks become notes.
- **Not guessed.** Statement type, row type, column period, currency, unit, company and
  `content_complete` stay `null`. PaddleOCR cannot identify them, and a heuristic would be
  a fabrication.
- **Checks.** A cell is marked `needs_review`, and an issue is added, when any of these holds:
  - OCR confidence is below 0.95. A high score is *not* treated as proof.
  - It contains digits that do not form a clean figure, e.g. `259.279,565.62`.
  - It holds a stray mark ("." or "。") or unexplained ink.
  - Its figure's format differs from the rest of its column, e.g. `2` among `x,xxx.xx`.
  - On a digital page, the figure is absent from the PDF's text layer.
- **Dashes.** PaddleOCR drops most printed "-" signs, so every cell it leaves empty is
  checked in the image. Ruling lines are removed first, and a single short horizontal
  stroke on the row's text line becomes `dash`. Other ink is marked `unreadable` and
  flagged for review.
- **PaddleX workaround.** With table orientation off, PaddleX 3.8 crashes when one OCR box
  spans several cells. `local_ocr._share_table_ocr` gives the table step the page's OCR
  pipeline.

### Hybrid mode (deterministic, no LLM routing)

| page | route |
|---|---|
| blank | skip |
| digital, text layer keeps the table layout | Gemini on the **native text** (existing text route) |
| otherwise: run local OCR, then (`hybrid.decide`) | |
| — no table, ≤ 6 figures, mean OCR confidence ≥ 0.90 | **accept local** (narrative page; no API call) |
| — tables with every figure parseable, no cell flagged, lowest figure confidence ≥ 0.97, ≥ 90 % of rows with the full column count, no text-layer disagreement | Gemini on the **structured OCR text** (tables as reconstructed; no image) |
| — anything else | Gemini on the **prepared image** (existing image route) |

Further safeguards:
- **Fallback.** A structured-OCR answer must contain only figures that are in the OCR
  output and cover at least 80 % of them; otherwise it is retried once with the image.
- **Cross-check.** Every Gemini figure is matched to the local OCR, which also gives it a
  `bbox`. A figure that local OCR did not read identically is flagged `needs_review`.
- **No paying twice.** If gemini mode already made a byte-identical request (same image,
  prompt, model and schema), hybrid reuses that result. The copied usage keeps the real
  cost visible.

### Common output (schema 1.1)

`schema.OutputPage` is a superset of Gemini's response schema (which is unchanged):
- **Provenance:** `value`, `bbox`, `confidence`, `needs_review` and `extraction_method`, per
  cell, table and page;
- **Nullable semantic fields**, so local output can leave them unset;
- **Normalised output:** every mode's page data is validated against it.

`extracted_document.json` also adds:
- a flat **`cells`** list, one row per table cell, ready for a spreadsheet: page, table,
  row label, note, column header, period, `raw_text`, status, value, `needs_review`,
  confidence, bbox, source image and method;
- `mode`, per-page `extraction_method`, `hybrid_decision` and timings.

## Benchmark: three modes on the audited report

```bash
python benchmark/run_benchmark.py -d output/sample1                    # score existing results
python benchmark/run_benchmark.py -d output/sample1 --run --force --modes local   # run (measured) then score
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

Results (6 pages, CPU: Intel i7-1355U, 12 logical cores, 15.7 GB RAM, no GPU; Gemini:
`gemini-3.5-flash-lite`, default thinking and media settings):

| | local | gemini | hybrid |
|---|---|---|---|
| figures exact at right row and column | **96/96** | **96/96** | **96/96** |
| wrong or missing figures | 0 | 0 | 0 |
| spurious figures | 1/98 (a dash read as "2", **flagged**) | 0/97 | 0/97 |
| negatives (parentheses) exact | 7/7 | 7/7 | 7/7 |
| years in headers and labels preserved | 29/29 | 29/29 | 29/29 |
| dashes correct | 168/238 | **231/238** | 205/238 |
| dashes reported as blank | 53 | 7 | 32 |
| blanks correct | **57/67** | 34/67 | 34/67 |
| all cells correct (status + value) | 80.1 % | **90.0 %** | 83.6 % |
| rows aligned | 100 % | 99.3 % | 99.3 % |
| tables with the right column count | 9/9 | 9/9 | 9/9 |
| cells flagged for review | 27 | 0 | 0 |
| time per page | tens of seconds to minutes | 11.6 s | 114.9 s (local OCR + Gemini) |
| API calls / tokens in / out | 0 | 6 / 9,270 / 23,950 | 6 / 9,028 / 23,993 |
| cost | $0 | $0.063 ($0.0104/page) | $0.063 ($0.0105/page) |
| local compute | CPU only; ~1.5 GB packages + 0.6 GB models | network only | as local |

What the numbers show:
- **Figures are not the differentiator here.** All three modes transcribed every figure
  exactly, including decimals, parentheses, Nepali-calendar years and the 77-DPI pages.
  PaddleOCR's one wrong value (a "-" read as "2") was flagged, not presented as fact.
- **Dashes versus blanks is where the modes differ, and each fails differently.**
  - PaddleOCR drops most dashes. The pixel check recovers about two thirds, and many of
    the rest are flagged.
  - Gemini reads dashes best, but on page 11 and page 7 it **invented 26 dashes** (raw text
    `_`) in cells that are visibly empty, and it missed 7 real ones.
  - For a credit spread, nil and not-presented mean the same thing, so both errors are
    low-impact. They still show that neither engine is a reliable source of truth for that
    distinction.
- **Hybrid saved nothing on this document.**
  - The quality gate is strict: one flagged cell sends the page to the image route. So 5 of
    6 pages went to the image route, the same call gemini mode makes.
  - On the one page sent as structured OCR text (page 5), input tokens fell only from 1,545
    to 1,303, while output tokens (about 3,500 of JSON) dominate the cost. The cost per page
    was the same, $0.0091.
  - That page also inherited PaddleOCR's missing dashes.
  - So the structured-OCR route does not cut Gemini cost meaningfully: output size, not
    input, drives cost.
- **Local mode is free but slow and heavy.** It takes tens of seconds to minutes per page
  on this CPU, against about 12 s for a Gemini call. It also needs about 1.5 GB of packages
  plus 0.6 GB of models. In exchange the document never leaves the machine, and every cell
  has coordinates and a confidence.
- **Not measured:** digital PDFs (none in the samples), where hybrid's native-text route
  should save the image call entirely, and a second document's ground truth. Treat these
  results as one document's evidence, not a general verdict.

## Phase 2 dependencies and licences

| package | licence |
|---|---|
| google-genai (official Gemini SDK) | Apache-2.0 |
| onnxruntime | MIT |
| python-dotenv | BSD-3-Clause |
| pydantic (installed by google-genai) | MIT |
| PP-LCNet_x1_0_doc_ori model weights | Apache-2.0 |
| paddleocr, paddlex, paddlepaddle 3.2.2 (local / hybrid only, `requirements-local.txt`) | Apache-2.0 |
| PP-StructureV3 model weights (downloaded once to `~/.paddlex/official_models`) | Apache-2.0 |

## Phase 2 status and limitations

- **Live API: tested on 6 pages only** (to limit cost, $0.07 in total). The first live call
  exposed a schema bug that the mocked tests could not catch: a field named `title` was
  stripped as JSON-Schema metadata, so the API rejected the schema with HTTP 400. It is fixed
  and covered by a test. A full-document run has not been done yet.
- **Optional settings.** `GEMINI_THINKING_LEVEL` and `GEMINI_MEDIA_RESOLUTION` are left at
  the model's defaults. For dense, small-print tables, `MEDIA_RESOLUTION_HIGH` may improve
  accuracy at a higher cost per image. Compare both on the benchmark once a key is available.
- **No live check on low-resolution scans.** Many pages are only 77 DPI. Inspect the
  `issues`, `ambiguous` and `unreadable` cells on the first live run.
- **Routing thresholds are heuristics.** They come from the two scanned benchmarks and
  synthetic digital pages, and should be re-tuned on real digital bank documents.
- **Sequential processing.** Pages are processed one at a time, which keeps rate limits
  simple. Parallel calls are an easy later optimisation.
