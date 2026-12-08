"""Benchmark scorer (benchmark/run_benchmark.py). Pure scoring: no API calls."""

from __future__ import annotations

import json
import sys
from decimal import Decimal

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "benchmark"))
import run_benchmark as bench  # noqa: E402


GT = {"page_number": 4, "tables": [{"title": "T", "columns": ["2082", "2081"], "rows": [
    {"label": "Revenue", "note_ref": "5", "cells": ["1,000.50", "-"]},
    {"label": "Cost of sales", "note_ref": None, "cells": ["(400.25)", ""]},
    {"label": "Profit for the year 2082", "note_ref": None, "cells": ["600.25", "0"]}]}]}


def _as_extraction(gt_page: dict, swap=None) -> dict:
    def cell(k, raw):
        raw = (swap or {}).get(raw, raw)
        st = bench._gt_status(raw) if raw not in ("?",) else "unreadable"
        return {"column_index": k, "raw_text": raw, "status": st}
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
    for check in gt["arithmetic_checks"]:
        assert sum(Decimal(x.replace(",", "")) for x in check["sum"]) == Decimal(check["equals"].replace(",", ""))
