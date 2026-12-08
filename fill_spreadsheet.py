"""Fill the bank's spreadsheet template from a case (no API calls; re-run freely after editing rules).

    python fill_spreadsheet.py --case output/cases/<case>/case.json
    python fill_spreadsheet.py --case output/cases/<case>/case.json --output spread.xlsx
    python fill_spreadsheet.py --make-master "filled customer copy.xlsx"    # rebuild the blank master

Placement rules: spreadsheet/mapping.toml. Default template: templates/credit_spread_template.xlsx.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from spreadsheet import DEFAULT_TEMPLATE, Mapping, fill_spreadsheet, make_master_template
from spreadsheet.mapper import MAPPING_FILE


def default_output(case_file: Path, case: dict) -> Path:
    return case_file.parent / f"{case['case_id']}_spread.xlsx"


def print_report(report: dict) -> None:
    cols = ", ".join(f"FY {c['fiscal_year']} ({c['basis']}, {c['source_document']})" for c in report["columns"])
    print(f"\nSpreadsheet: {report['output']}  ({report['status']})")
    print(f"Columns    : {cols}")
    print(f"Cells      : {report['cells_written']} filled; {len(report['unmapped'])} lines not placed; "
          f"{report['conflicts']} conflicts between documents")
    for c in report["checks"]:
        if c["status"] != "ok":
            print(f"  ! FY {c['fiscal_year']} {c['check']}: {c['status']} "
                  f"(template {c['template_value']}, document {c['document_value']})")
    ok = sum(1 for c in report["checks"] if c["status"] == "ok")
    print(f"Checks     : {ok}/{len(report['checks'])} ok (details on the Review sheet)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fill the spreadsheet template from a case.")
    parser.add_argument("--case", type=Path, help="case.json written by run_pipeline.py")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--mapping", type=Path, default=MAPPING_FILE)
    parser.add_argument("--output", type=Path, help="Default: <case folder>/<case>_spread.xlsx")
    parser.add_argument("--make-master", type=Path, metavar="FILLED_COPY",
                        help="Build the blank master (--template) from a filled copy, then stop.")
    args = parser.parse_args(argv)
    mapping = Mapping.load(args.mapping)

    if args.make_master:
        # The current master (if any) tells template labels from labels typed into "other" rows.
        reference = args.template if args.template.is_file() else None
        cleared = make_master_template(args.make_master, args.template, mapping, reference)
        print(f"Blank master written to {args.template}: cleared {cleared['typed']} typed entries, "
              f"{cleared['analyst_formulas']} hand-made formulas and {cleared['custom_labels']} custom labels; "
              f"template formulas kept.")
        for label in cleared["range_labels"]:
            print(f"  check: label kept inside a summed range (template or customer?): {label}")
        return 0
    if not args.case:
        parser.error("give --case (or --make-master)")
    case = json.loads(args.case.read_text(encoding="utf-8"))
    report = fill_spreadsheet(case, args.output or default_output(args.case, case), args.template, mapping)
    print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
