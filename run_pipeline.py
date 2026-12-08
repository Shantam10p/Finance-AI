"""Run the complete pipeline (Phase 1 ingestion + Phase 2 extraction), or Phase 2 alone.

    python run_pipeline.py --input samples/statement.pdf --output output/
    python run_pipeline.py --document-dir output/<document_id>
    python run_pipeline.py --document-dir output/<document_id> --dry-run   # nothing sent to Gemini
    python run_pipeline.py --document-dir output/<document_id> --mode local  # PaddleOCR only, offline

Mode: --mode, else EXTRACTION_MODE in .env, else gemini. Results go to extraction/ (gemini),
extraction_local/ or extraction_hybrid/.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from extraction import GeminiSettings, run_extraction
from extraction.config import MODES, mode_from_env
from extraction.gemini import GeminiConfigError
from extraction.local_ocr import LocalOCRUnavailable
from extraction.pipeline import Phase1OutputError, output_dir_name
from ingestion import IngestionError, process_document
from ingestion.pipeline import default_document_id
from ingestion.validation import read_input_file, sha256_bytes


def parse_pages(spec: str | None) -> set[int] | None:
    if not spec:
        return None
    pages: set[int] = set()
    for part in spec.split(","):
        start, _, end = part.strip().partition("-")
        pages.update(range(int(start), int(end or start) + 1))
    return pages


def ensure_phase1(input_pdf: Path, output_root: Path, document_id: str | None) -> Path:
    """Run Phase 1 unless an identical completed run already exists."""
    data = read_input_file(input_pdf)
    doc_id = document_id or default_document_id(input_pdf, sha256_bytes(data))
    doc_dir = output_root / doc_id
    manifest_path = doc_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("file_hash") == sha256_bytes(data) and manifest.get("status") in ("completed", "completed_with_errors"):
            logging.info("Phase 1 output already exists for this file; reusing %s", doc_dir)
            return doc_dir
    process_document(input_pdf, output_root, document_id=doc_id)
    return doc_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 1 + Phase 2 financial document pipeline.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", "-i", type=Path, help="PDF to ingest and extract.")
    source.add_argument("--document-dir", "-d", type=Path, help="Existing Phase 1 output folder (Phase 2 only).")
    parser.add_argument("--output", "-o", type=Path, default=Path("output"), help="Output root (with --input).")
    parser.add_argument("--document-id", help="Document folder name (with --input).")
    parser.add_argument("--pages", help="Only these pages, e.g. '7,12' or '1-5'.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Orientation and routing only; writes plan.json and calls no API.")
    parser.add_argument("--mode", choices=MODES,
                        help="gemini | local | hybrid (default: EXTRACTION_MODE in .env, else gemini).")
    parser.add_argument("--force", action="store_true", help="Ignore cached extraction results.")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    # Keep third-party HTTP logging quiet: request details must not end up in logs.
    for noisy in ("httpx", "httpcore", "httpx2", "google_genai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        mode = args.mode or mode_from_env()
        doc_dir = ensure_phase1(args.input, args.output, args.document_id) if args.input else args.document_dir
        document = run_extraction(doc_dir, GeminiSettings.from_env(), dry_run=args.dry_run,
                                  pages=parse_pages(args.pages), force=args.force, mode=mode)
    except (IngestionError, Phase1OutputError, GeminiConfigError, LocalOCRUnavailable, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    totals = document["totals"]
    run = totals["this_run"]
    print(f"\nDocument : {document['document_id']}  ({document['status']})")
    print(f"Mode     : {document['mode']}")
    print(f"Model    : {document['model'] or 'none (local only)'}")
    print(f"Pages    : {totals['pages']} | completed {totals['completed']} | skipped {totals['skipped']} | "
          f"failed {totals['failed']} | planned {totals['planned']} | from cache {totals['reused_from_cache']} | "
          f"orientation corrected {totals['orientation_corrected']}")
    cost = run["estimated_cost_usd"]
    print(f"This run : {run['api_calls']} API calls, {run['retries']} retries, {run['input_tokens']} in / "
          f"{run['output_tokens'] + run['thinking_tokens']} out tokens, est. "
          f"{'$%.4f' % cost if cost is not None else 'n/a'}; local OCR {run['local_ocr_seconds']} s; "
          f"{totals['cells_needing_review']} cells need review\n")
    print(f"{'page':>4}  {'route':<15} {'orient':>6}  {'status':<10} reason / warnings")
    for p in document["pages"]:
        rot = str(p["orientation_correction"]) if p["orientation_correction"] else "-"
        detail = (p["error"] or {}).get("message") or p["route_reason"] or ""
        if p["warnings"]:
            detail += f"  [{', '.join(p['warnings'][:3])}]"
        print(f"{p['page_number']:>4}  {p['route'] or '-':<15} {rot:>6}  {p['status']:<10} {detail}")
    name = "plan.json" if args.dry_run else "extracted_document.json"
    print(f"\nOutput   : {doc_dir / output_dir_name(document['mode']) / name}")
    return 0 if document["status"] in ("completed", "planned") else 1


if __name__ == "__main__":
    sys.exit(main())
