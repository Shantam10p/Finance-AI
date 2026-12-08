"""Command-line entry point for Phase 1 document ingestion.

Example:
    python main.py --input sample.pdf --output output/
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from dataclasses import replace

from ingestion import IngestionError, PipelineConfig, process_document

EXIT_OK, EXIT_PAGE_ERRORS, EXIT_FAILED = 0, 1, 2


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest a financial PDF: validate, classify pages, "
                                                 "extract page images and text, and write a manifest.")
    parser.add_argument("--input", "-i", required=True, help="Path to the PDF to process.")
    parser.add_argument("--output", "-o", default="output", help="Output root folder (default: output/).")
    parser.add_argument("--document-id", help="Folder name / id for this document "
                                              "(default: <file stem>_<first 8 chars of sha256>).")
    parser.add_argument("--dpi", type=int, default=PipelineConfig.render_dpi,
                        help=f"Render resolution for rendered pages (default: {PipelineConfig.render_dpi}).")
    parser.add_argument("--no-verify", action="store_true",
                        help="Skip the render comparison that confirms an embedded scan matches its page.")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing output folder for this document.")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    config = replace(PipelineConfig(), render_dpi=args.dpi, verify_embedded=not args.no_verify)

    try:
        manifest = process_document(args.input, args.output, config,
                                    document_id=args.document_id, overwrite=args.overwrite)
    except IngestionError as exc:
        print(f"ERROR [{exc.code}]: {exc}", file=sys.stderr)
        return EXIT_FAILED

    pages = manifest["pages"]
    print(f"\nDocument : {manifest['document_id']}")
    print(f"Status   : {manifest['status']}")
    print(f"Pages    : {manifest['total_pages']}  {dict(Counter(p['page_type'] for p in pages))}")
    print(f"Output   : {args.output.rstrip('/')}/{manifest['document_id']}/manifest.json\n")
    print(f"{'page':>4}  {'type':<12} {'source':<9} {'file':<20} {'size':>11} {'dpi':>6}  warnings")
    for p in pages:
        size = f"{p['width']}x{p['height']}" if p["width"] else "-"
        print(f"{p['page_number']:>4}  {p['page_type'] or '-':<12} {p['image_source'] or '-':<9} "
              f"{p['image_file'] or '-':<20} {size:>11} {p['estimated_dpi'] or '-':>6}  "
              f"{', '.join(p['warnings']) or (p['error'] or {}).get('message', '')}")
    return {"completed": EXIT_OK, "completed_with_errors": EXIT_PAGE_ERRORS}.get(manifest["status"], EXIT_FAILED)


if __name__ == "__main__":
    sys.exit(main())
