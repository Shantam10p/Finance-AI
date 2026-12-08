# Financial Document Processing — Phase 1

- **Phase 1 (ingestion, `ingestion/`, `main.py`):** validates a customer-submitted PDF,
  inspects and classifies every page, extracts the best available page image and any native
  text, measures basic image quality, and writes a manifest. It runs entirely locally, with no
  AI models, OCR or network calls.

## Install

Requires Python 3.10+ (developed and tested on 3.13, Windows 11).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt   # runtime: pypdfium2, Pillow, numpy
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

There are 37 tests. Synthetic fixtures are generated on the fly, and the benchmark samples
in `samples/` are processed by the full pipeline and cross-checked with pypdf.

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
