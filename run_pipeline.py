"""Run the complete pipeline (Phase 1 ingestion + Phase 2 extraction) on one or more documents.

    python run_pipeline.py --input samples/statement.pdf
    python run_pipeline.py --input audited_2081_82.pdf provisional_2082_83.pdf --case rajshree
    python run_pipeline.py --document-dir output/<document_id>
    python run_pipeline.py --document-dir output/<document_id> --dry-run   # nothing sent to Gemini

With more than one document (or --case), the documents are merged into
output/cases/<case_id>/case.json, which assigns each fiscal year to its best source.
--spreadsheet then fills the bank's template: output/cases/<case_id>/<case_id>_spread.xlsx.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from extraction import GeminiSettings, build_case, run_extraction
from extraction.gemini import GeminiConfigError
from extraction.pipeline import OUTPUT_DIR, Phase1OutputError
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


def print_document(document: dict, doc_dir: Path, dry_run: bool) -> None:
    totals = document["totals"]
    run = totals["this_run"]
    profile = document.get("document_profile") or {}
    print(f"\nDocument : {document['document_id']}  ({document['status']})")
    if profile and not dry_run:
        print(f"Profile  : {profile.get('company_name')} | {profile.get('statement_basis')} | "
              f"fiscal years {', '.join(profile.get('fiscal_years') or []) or 'n/a'} | "
              f"{profile.get('currency') or '?'} x{profile.get('unit_multiplier')}"
              f"{' (assumed)' if profile.get('unit_assumed') else ''}")
    print(f"Model    : {document['model']}")
    print(f"Pages    : {totals['pages']} | completed {totals['completed']} | skipped {totals['skipped']} | "
          f"failed {totals['failed']} | planned {totals['planned']} | from cache {totals['reused_from_cache']} | "
          f"orientation corrected {totals['orientation_corrected']}")
    cost = run["estimated_cost_usd"]
    print(f"This run : {run['api_calls']} API calls, {run['retries']} retries, {run['input_tokens']} in / "
          f"{run['output_tokens'] + run['thinking_tokens']} out tokens, est. "
          f"{'$%.4f' % cost if cost is not None else 'n/a'}; "
          f"{totals['cells_needing_review']} cells need review\n")
    print(f"{'page':>4}  {'route':<15} {'orient':>6}  {'status':<10} reason / warnings")
    for p in document["pages"]:
        rot = str(p["orientation_correction"]) if p["orientation_correction"] else "-"
        detail = (p["error"] or {}).get("message") or p["route_reason"] or ""
        if p["warnings"]:
            detail += f"  [{', '.join(p['warnings'][:3])}]"
        print(f"{p['page_number']:>4}  {p['route'] or '-':<15} {rot:>6}  {p['status']:<10} {detail}")
    name = "plan.json" if dry_run else "extracted_document.json"
    print(f"\nOutput   : {doc_dir / OUTPUT_DIR / name}")


def print_case(case: dict) -> None:
    print(f"\nCase     : {case['case_id']}  ({case['status']})  {case['company_name'] or ''}")
    for p in case["periods"]:
        alts = ", ".join(f"{a['document_id']} ({a['statement_basis']}, {a['role']}, "
                         f"{a.get('figures_differing', 0)}/{a.get('figures_compared', 0)} differ)"
                         for a in p["alternatives"])
        print(f"  FY {p['fiscal_year']}: {p['source_document']} ({p['statement_basis']}, {p['role']})"
              + (f"  | also in: {alts}" if alts else ""))
    for w in case["warnings"]:
        print(f"  ! {w}")
    print(f"Output   : {case['case_file']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 1 + Phase 2 financial document pipeline.")
    parser.add_argument("--input", "-i", type=Path, nargs="+", action="extend", default=[],
                        help="One or more PDFs to ingest and extract.")
    parser.add_argument("--document-dir", "-d", type=Path, nargs="+", action="extend", default=[],
                        help="Existing Phase 1 output folders (Phase 2 only).")
    parser.add_argument("--output", "-o", type=Path, default=Path("output"), help="Output root.")
    parser.add_argument("--document-id", help="Document folder name (with a single --input).")
    parser.add_argument("--case", help="Case name for merging several documents (default: the company).")
    parser.add_argument("--spreadsheet", action="store_true",
                        help="Fill the spreadsheet template from the case (see fill_spreadsheet.py).")
    parser.add_argument("--pages", help="Only these pages, e.g. '7,12' or '1-5' (single document only).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Orientation and routing only; writes plan.json and calls no API.")
    parser.add_argument("--force", action="store_true", help="Ignore cached extraction results.")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    n_docs = len(args.input) + len(args.document_dir)
    if not n_docs:
        parser.error("give at least one --input or --document-dir")
    if n_docs > 1 and (args.pages or args.document_id):
        parser.error("--pages and --document-id apply to a single document")

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    # Keep third-party HTTP logging quiet: request details must not end up in logs.
    for noisy in ("httpx", "httpcore", "httpx2", "httpcore2", "google_genai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    settings = GeminiSettings.from_env()
    results: list[tuple[Path, dict]] = []
    try:
        doc_dirs = [ensure_phase1(p, args.output, args.document_id) for p in args.input] + list(args.document_dir)
        for doc_dir in doc_dirs:
            document = run_extraction(doc_dir, settings, dry_run=args.dry_run,
                                      pages=parse_pages(args.pages), force=args.force)
            print_document(document, doc_dir, args.dry_run)
            results.append((doc_dir, document))
    except (IngestionError, Phase1OutputError, GeminiConfigError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    ok = all(d["status"] in ("completed", "planned") for _, d in results)
    if not args.dry_run and (n_docs > 1 or args.case or args.spreadsheet):
        case = build_case(results, args.case, args.output)
        print_case(case)
        ok = ok and case["status"] != "failed"
        if args.spreadsheet:
            from fill_spreadsheet import print_report
            from spreadsheet import fill_spreadsheet
            case_file = Path(case["case_file"])
            print_report(fill_spreadsheet(case, case_file.parent / f"{case['case_id']}_spread.xlsx"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
