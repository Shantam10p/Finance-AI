"""Score the Gemini extraction against a hand-verified ground truth.

    # score the existing results in output/<document_id>/extraction (nothing is sent anywhere)
    python benchmark/run_benchmark.py --document-dir output/sample1

    # extract the ground-truth pages first (calls the Gemini API: about $0.01 per page), then score
    python benchmark/run_benchmark.py --document-dir output/sample1 --run

Only the ground-truth pages are scored. Results: benchmark/results/<document_id>.json and .md.

Scoring (per ground-truth page):
  rows      GT rows are aligned to extracted rows in order, by label similarity, across all
            tables on the page (so a table split or merged by the extractor still aligns).
  columns   each GT column is mapped to the extracted column that holds its figures
            (majority vote over aligned rows; position for columns without figures).
  figures   exact: the printed figure, parsed with the pipeline's own parser, is identical
            (every digit, decimals and sign) at the aligned row and mapped column.
  statuses  dash / zero / blank cells must carry the same status.
  safety    wrong or missing figures that the output marked ambiguous / unreadable / missing,
            versus those it presented as fact.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from extraction.pipeline import OUTPUT_DIR, REVIEW_STATUSES  # noqa: E402
from extraction.validation import parse_amount  # noqa: E402

DEFAULT_GT = ROOT / "benchmark" / "ground_truth" / "audited_financials_2081_82.json"
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


# --------------------------------------------------------------------------- helpers

def _norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (label or "").lower())


def _similar(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _amount(raw: str) -> Decimal | None:
    return parse_amount(raw) if raw and re.search(r"\d", raw) else None


def _gt_status(raw: str) -> str:
    if raw == "":
        return "blank"
    if raw.strip() in ("-", "–", "—"):
        return "dash"
    value = _amount(raw)
    if value is None:
        return "text"
    return "zero" if value == 0 else "number"


def align_rows(gt: list[str], ex: list[str], threshold: float = 0.6) -> dict[int, int]:
    """Monotonic alignment (DP) maximising total label similarity; returns gt index -> ex index."""
    n, m = len(gt), len(ex)
    sim = [[_similar(g, e) for e in ex] for g in gt]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            take = sim[i][j] + best[i + 1][j + 1] if sim[i][j] >= threshold else -1.0
            best[i][j] = max(take, best[i + 1][j], best[i][j + 1])
    out, i, j = {}, 0, 0
    while i < n and j < m:
        if sim[i][j] >= threshold and best[i][j] == sim[i][j] + best[i + 1][j + 1]:
            out[i] = j
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


# --------------------------------------------------------------------------- scoring

@dataclass
class Score:
    numeric_total: int = 0
    numeric_exact: int = 0              # right figure, right row, right column
    numeric_found_anywhere: int = 0     # right figure somewhere in the page's tables
    numeric_wrong_value: int = 0        # a different figure at the right position
    numeric_missing: int = 0            # nothing / non-figure at the right position
    errors_flagged: int = 0             # of wrong or missing figures, flagged for review
    negatives_total: int = 0
    negatives_exact: int = 0
    status_total: dict = field(default_factory=lambda: {"dash": 0, "zero": 0, "blank": 0})
    status_correct: dict = field(default_factory=lambda: {"dash": 0, "zero": 0, "blank": 0})
    dash_read_as_blank: int = 0
    cells_total: int = 0
    cells_correct: int = 0              # status and (for figures) value both right
    rows_total: int = 0
    rows_aligned: int = 0
    tables_gt: int = 0
    tables_extracted: int = 0
    columns_correct_tables: int = 0     # GT tables whose aligned extracted table has the same column count
    years_total: int = 0
    years_preserved: int = 0
    spurious_figures: int = 0           # extracted figures that match no GT figure on the page
    extracted_figures: int = 0
    review_flags: int = 0               # extracted cells marked ambiguous / unreadable / missing
    errors: list = field(default_factory=list)

    def add(self, other: "Score") -> None:
        for k, v in vars(other).items():
            if isinstance(v, int):
                setattr(self, k, getattr(self, k) + v)
            elif isinstance(v, dict):
                for kk, vv in v.items():
                    getattr(self, k)[kk] += vv
            elif isinstance(v, list):
                getattr(self, k).extend(v)

    def summary(self) -> dict:
        pct = lambda a, b: round(100.0 * a / b, 1) if b else None  # noqa: E731
        wrong = self.numeric_wrong_value + self.numeric_missing
        return {
            "figures_exact_pct": pct(self.numeric_exact, self.numeric_total),
            "figures_exact": f"{self.numeric_exact}/{self.numeric_total}",
            "figures_found_anywhere_pct": pct(self.numeric_found_anywhere, self.numeric_total),
            "figures_wrong_value": self.numeric_wrong_value,
            "figures_missing": self.numeric_missing,
            "wrong_or_missing_flagged": f"{self.errors_flagged}/{wrong}",
            "spurious_figures": f"{self.spurious_figures}/{self.extracted_figures}",
            "negatives_exact": f"{self.negatives_exact}/{self.negatives_total}",
            "dash_correct": f"{self.status_correct['dash']}/{self.status_total['dash']}",
            "dash_read_as_blank": self.dash_read_as_blank,
            "zero_correct": f"{self.status_correct['zero']}/{self.status_total['zero']}",
            "blank_correct": f"{self.status_correct['blank']}/{self.status_total['blank']}",
            "cells_correct_pct": pct(self.cells_correct, self.cells_total),
            "rows_aligned_pct": pct(self.rows_aligned, self.rows_total),
            "tables_gt_vs_extracted": f"{self.tables_gt}/{self.tables_extracted}",
            "tables_with_right_column_count": f"{self.columns_correct_tables}/{self.tables_gt}",
            "years_preserved": f"{self.years_preserved}/{self.years_total}",
            "cells_flagged_for_review": self.review_flags,
        }


def score_page(gt_page: dict, data: dict | None) -> Score:
    s = Score()
    gt_rows = [(ti, ri, r) for ti, t in enumerate(gt_page["tables"]) for ri, r in enumerate(t["rows"])]
    s.tables_gt = len(gt_page["tables"])
    gt_figures = [_amount(c) for _, _, r in gt_rows for c in r["cells"] if _gt_status(c) in ("number", "zero")]
    for _, _, r in gt_rows:
        for c in r["cells"]:
            st = _gt_status(c)
            s.cells_total += 1
            if st == "number":
                s.numeric_total += 1
                s.negatives_total += _amount(c) < 0
            if st in s.status_total:
                s.status_total[st] += 1
    s.rows_total = len(gt_rows)
    for t in gt_page["tables"]:
        s.years_total += sum(len(_YEAR.findall(c)) for c in t["columns"])
        s.years_total += sum(len(_YEAR.findall(r["label"])) for r in t["rows"])
    if not data:
        s.numeric_missing = s.numeric_total
        s.errors.append(f"page {gt_page['page_number']}: no extraction")
        return s

    ex_tables = data.get("tables", [])
    s.tables_extracted = len(ex_tables)
    ex_rows = [(ti, r) for ti, t in enumerate(ex_tables) for r in t["rows"]]
    ex_cells = [c for _, r in ex_rows for c in r["cells"]]
    s.review_flags = sum(1 for c in ex_cells if c["status"] in REVIEW_STATUSES)
    ex_figures = [_amount(c["raw_text"]) for c in ex_cells if c["status"] in ("number", "zero")]
    ex_figures = [v for v in ex_figures if v is not None]
    s.extracted_figures = len(ex_figures)
    gt_pool = list(gt_figures)
    for v in ex_figures:
        if v in gt_pool:
            gt_pool.remove(v)
        else:
            s.spurious_figures += 1
    ex_pool = list(ex_figures)

    aligned = align_rows([r["label"] for _, _, r in gt_rows], [r["label"] for _, r in ex_rows])
    s.rows_aligned = len(aligned)

    # Column mapping per (GT table, extracted table), by where the GT figures sit.
    votes: dict[tuple[int, int], dict[int, dict[int, int]]] = {}
    for gi, ei in aligned.items():
        gti, _, grow = gt_rows[gi]
        eti, erow = ex_rows[ei]
        for k, raw in enumerate(grow["cells"]):
            v = _amount(raw)
            if v is None or v == 0:
                continue
            for c in erow["cells"]:
                if _amount(c["raw_text"]) == v:
                    votes.setdefault((gti, eti), {}).setdefault(k, {}).setdefault(c["column_index"], 0)
                    votes[(gti, eti)][k][c["column_index"]] += 1
    mapping: dict[tuple[int, int], dict[int, int]] = {}
    for key, cols in votes.items():
        mapping[key] = {k: max(js.items(), key=lambda kv: kv[1])[0] for k, js in cols.items()}

    def column_for(gti: int, eti: int, k: int) -> int:
        m = mapping.get((gti, eti), {})
        if k in m:
            return m[k]
        offsets = {j - kk for kk, j in m.items()}
        return k + (offsets.pop() if len(offsets) == 1 else 0)

    # Table-level structure: the extracted table most GT rows of each GT table aligned to.
    for gti, t in enumerate(gt_page["tables"]):
        targets = [ex_rows[aligned[gi]][0] for gi, (ti, _, _) in enumerate(gt_rows) if ti == gti and gi in aligned]
        if targets:
            eti = max(set(targets), key=targets.count)
            if len(ex_tables[eti]["columns"]) == len(t["columns"]):
                s.columns_correct_tables += 1
            headers = " ".join(c.get("header") or "" for c in ex_tables[eti]["columns"])
            s.years_preserved += sum(1 for c in t["columns"] for y in _YEAR.findall(c) if y in headers)

    for gi, (gti, _, grow) in enumerate(gt_rows):
        erow = ex_rows[aligned[gi]][1] if gi in aligned else None
        eti = ex_rows[aligned[gi]][0] if gi in aligned else None
        if erow is not None:
            s.years_preserved += sum(1 for y in _YEAR.findall(grow["label"]) if y in (erow["label"] or ""))
        for k, raw in enumerate(grow["cells"]):
            st = _gt_status(raw)
            cell = None
            if erow is not None:
                j = column_for(gti, eti, k)
                cell = next((c for c in erow["cells"] if c["column_index"] == j), None)
            ex_val = _amount(cell["raw_text"]) if cell and cell["status"] in ("number", "zero") else None
            flagged = bool(cell and cell["status"] in REVIEW_STATUSES)
            where = f"p{gt_page['page_number']} '{grow['label']}' col {k}"
            if st == "number":
                v = _amount(raw)
                if v in ex_pool:
                    s.numeric_found_anywhere += 1
                    ex_pool.remove(v)
                if ex_val == v:
                    s.numeric_exact += 1
                    s.cells_correct += 1
                    s.negatives_exact += v < 0
                else:
                    if ex_val is not None:
                        s.numeric_wrong_value += 1
                        s.errors.append(f"{where}: {raw} read as {cell['raw_text']}")
                    else:
                        s.numeric_missing += 1
                        got = (cell["raw_text"] or cell["status"]) if cell else ("no row" if erow is None else "no cell")
                        s.errors.append(f"{where}: {raw} missing (got {got})")
                    s.errors_flagged += flagged
            else:
                ok = cell is not None and cell["status"] == st and (st != "zero" or ex_val == 0)
                if st in s.status_correct:
                    s.status_correct[st] += ok
                if st == "dash" and cell is not None and cell["status"] == "blank":
                    s.dash_read_as_blank += 1
                s.cells_correct += ok
    return s


# --------------------------------------------------------------------------- report

def load_records(doc_dir: Path, pages: list[int]) -> dict[int, dict]:
    records = {}
    for n in pages:
        f = doc_dir / OUTPUT_DIR / f"page_{n:02d}.json"
        if f.is_file():
            records[n] = json.loads(f.read_text(encoding="utf-8"))
    return records


def cost_and_time(records: dict[int, dict]) -> dict:
    total = {"pages": len(records), "api_calls": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0,
             "estimated_cost_usd": 0.0, "gemini_seconds": 0.0, "routes": {}}
    for r in records.values():
        u = r.get("usage") or {}
        for k in ("api_calls", "input_tokens", "output_tokens", "thinking_tokens"):
            total[k] += u.get(k) or 0
        total["estimated_cost_usd"] += u.get("estimated_cost_usd") or 0.0
        total["gemini_seconds"] += (r.get("timing_seconds") or {}).get("gemini") or 0.0
        total["routes"][r.get("route") or r.get("status")] = total["routes"].get(r.get("route") or r.get("status"), 0) + 1
    n = max(1, len(records))
    total.update(seconds_per_page=round(total["gemini_seconds"] / n, 1),
                 cost_per_page_usd=round(total["estimated_cost_usd"] / n, 5),
                 estimated_cost_usd=round(total["estimated_cost_usd"], 5),
                 gemini_seconds=round(total["gemini_seconds"], 1))
    return total


def build_report(doc_dir: Path, gt: dict) -> dict:
    pages = [p["page_number"] for p in gt["pages"]]
    records = load_records(doc_dir, pages)
    report = {"document_dir": str(doc_dir), "ground_truth": gt["document"], "ground_truth_status": gt["status"],
              "pages": pages, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "model": next((r.get("model") for r in records.values()), None), "available_pages": sorted(records)}
    if not records:
        report["status"] = "no results"
        return report
    total, per_page = Score(), {}
    for gt_page in gt["pages"]:
        rec = records.get(gt_page["page_number"])
        sc = score_page(gt_page, rec.get("data") if rec and rec.get("status") == "completed" else None)
        per_page[gt_page["page_number"]] = sc.summary()
        total.add(sc)
    report.update(status="scored" if len(records) == len(pages) else "partial", summary=total.summary(),
                  per_page=per_page, errors=total.errors, cost_and_time=cost_and_time(records))
    return report


def to_markdown(report: dict) -> str:
    lines = [f"# Extraction benchmark: {report['ground_truth']}", "",
             f"Model `{report['model']}`, pages {', '.join(map(str, report['pages']))}. Ground truth: "
             f"**{report['ground_truth_status']}**. Generated {report['generated_at']}.", ""]
    if not report.get("summary"):
        return "\n".join(lines + ["No extraction results yet: run with --run, or run_pipeline.py first."])
    lines += ["| metric | value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in report["summary"].items()]
    lines += [f"| {k} | {v} |" for k, v in report["cost_and_time"].items() if k != "routes"]
    lines += ["", "## Figure errors", ""] + ([f"- {e}" for e in report["errors"]] or ["- none"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--document-dir", "-d", type=Path, required=True)
    parser.add_argument("--ground-truth", "-g", type=Path, default=DEFAULT_GT)
    parser.add_argument("--run", action="store_true", help="Extract the ground-truth pages first (uses the Gemini API).")
    parser.add_argument("--force", action="store_true", help="With --run: ignore cached results (re-bills every page).")
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark" / "results")
    args = parser.parse_args(argv)

    gt = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    if args.run:
        from extraction import run_extraction
        run_extraction(args.document_dir, pages={p["page_number"] for p in gt["pages"]}, force=args.force)

    report = build_report(args.document_dir, gt)
    args.out.mkdir(parents=True, exist_ok=True)
    doc_id = args.document_dir.resolve().name
    (args.out / f"{doc_id}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    md = to_markdown(report)
    (args.out / f"{doc_id}.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
