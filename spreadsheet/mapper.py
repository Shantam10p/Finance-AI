"""Place a case's extracted figures into template cells (a plan; writer.py applies it).

For each fiscal year the case's selected source document is used. Its balance sheet and
profit and loss line items are matched to rules (mapping.toml); every placed figure keeps
its source (document, page, printed label and figure, rule). All arithmetic is done here,
in Python, from the printed figures: additions of several lines into one row, signs, the
fixed-assets note, scaling to the template's unit. Nothing is estimated.
"""

from __future__ import annotations

import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .template import TemplateConfig, TemplateMap, label_key

MAPPING_FILE = Path(__file__).with_name("mapping.toml")
_STATEMENTS = {"statement_of_financial_position": "position", "statement_of_profit_or_loss": "income",
               "statement_of_comprehensive_income": "income"}
_NOTE_TYPES = ("notes_to_financial_statements", "supporting_schedule")
_LIABILITY_HEADING = re.compile(r"liabilit|equity|net worth|shareholders|share holders|capital and|reserves")
_TOTAL_ASSETS = re.compile(r"^total assets?$")
# "Sources of funds / Application of funds" balance sheets (common in Nepal and India): capital and
# loans come first, assets second, with current liabilities deducted inside the application side.
_SOURCES = re.compile(r"^sources? of funds?\b")
_APPLICATION = re.compile(r"^applications? of funds?\b")
_CARRYING = re.compile(r"(carrying amount|net (book|carrying) (value|amount)|written down value).*")

# Printed decoration that does not change what a line is: list markers ("a)", "(ii)", "1.", "3.2"),
# "Less:" / "Add:" (the template applies signs itself) and a trailing "(net)".
_ITEM = r"(?:[a-z]|[ivx]{1,4}|\d{1,2})"
_LIST_MARKER = re.compile(rf"^\s*(?:\d{{1,2}}(?:\.\d{{1,2}})+\.?(?=\s)|\(\s*{_ITEM}\s*\)|{_ITEM}\s*[).:])\s*", re.I)
_SIGN_WORD = re.compile(r"^\s*(?:less|add)\s*(?:[:\-]\s*|\s+)", re.I)
_NET_SUFFIX = re.compile(r"\s*\(\s*net\s*\)\s*$", re.I)
_NON_CURRENT = re.compile(r"\bnon current\b")
_CURRENT = re.compile(r"\bcurrent\b")


def match_key(label: str | None) -> str:
    """The label as rules see it: decoration removed, then lower-cased without punctuation."""
    s, previous = str(label or ""), None
    while s != previous:
        previous = s
        s = _NET_SUFFIX.sub("", _SIGN_WORD.sub("", _LIST_MARKER.sub("", s)))
    return label_key(s)


@dataclass
class Rule:
    target: str
    statement: str
    patterns: list[re.Pattern]
    sign: int = 1
    expand: bool = False
    special: str | None = None
    signed: bool = False
    section: str | None = None             # "current" / "non_current": only lines printed in that section

    def matches(self, key: str) -> bool:
        return any(p.fullmatch(key) for p in self.patterns)


def _compile(patterns: list[str]) -> list[re.Pattern]:
    return [re.compile(p) for p in patterns]


@dataclass
class Mapping:
    template: TemplateConfig
    output: dict
    rules: list[Rule]
    ignore: list[re.Pattern]
    fixed_assets: dict
    checks: list[dict]
    net_of_gross: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = MAPPING_FILE) -> "Mapping":
        d = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        rules = [Rule(r["target"], r["statement"], _compile(r["match"]), r.get("sign", 1), r.get("expand", False),
                      r.get("special"), r.get("signed", False), r.get("section")) for r in d["rule"]]
        out = d["output"]
        return cls(TemplateConfig.from_dict(d["template"]), out, rules, _compile(out.get("ignore", [])),
                   d.get("fixed_assets", {}), d.get("check", []), d.get("net_of_gross", {}))

    def rule_for(self, key: str, statement: str, sheet: str | None, section: str | None = None) -> Rule | None:
        for rule in self.rules:
            if rule.statement != statement:
                continue
            if sheet and statement == "position" and rule.target.split("|")[0].strip() != sheet:
                continue
            if rule.section and rule.section != section:
                continue
            if rule.matches(key):
                return rule
        return None


@dataclass
class Line:
    """One printed figure: a row of a statement or note, for one fiscal year."""
    document_id: str
    page_number: int
    table_index: int
    row_index: int
    table_title: str | None
    note_number: str | None
    label: str
    note_ref: str | None
    row_type: str | None
    statement: str | None
    fiscal_year: str | None
    column_header: str | None
    raw_text: str
    status: str
    amount: float | None
    fiscal_year_from: str | None = None       # "column" or "row_label"
    side: str | None = None
    section: str | None = None                # balance sheet: "current" / "non_current", from headings

    @property
    def key(self) -> str:
        return match_key(self.label)

    def source(self) -> dict:
        return {"document_id": self.document_id, "page_number": self.page_number, "label": self.label,
                "column": self.column_header, "raw_text": self.raw_text, "amount": self.amount}


@dataclass
class Fill:
    sheet: str
    row: int
    column: int
    fiscal_year: str
    template_label: str
    amount: float = 0.0                      # in currency units, signed as entered
    sources: list[dict] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    slot_label: str | None = None            # label written into an unlabelled "other" row
    computed_by_template: bool = False       # the cell is a template formula: checked, not written


@dataclass
class Plan:
    columns: list[dict]                       # fiscal_year, column, basis, source_document
    fills: dict[tuple[str, int, int], Fill]
    unmapped: list[dict]
    ignored: list[dict]
    notes: list[str]
    lines: dict[str, list[Line]]              # fiscal year -> its source document's lines
    not_filled: list[dict] = field(default_factory=list)   # years left out on purpose, with the reason


# --------------------------------------------------------------------------- reading the case

def _lines(case: dict, document_id: str, fiscal_year: str | None) -> list[Line]:
    """A document's cells for one fiscal year, or all of them (fiscal_year None)."""
    out = []
    for c in case["cells"]:
        if c["document_id"] != document_id or (fiscal_year and c.get("fiscal_year") != fiscal_year):
            continue
        out.append(Line(c["document_id"], c["page_number"], c["table_index"], c["row_index"], c.get("table_title"),
                        c.get("note_number"), c.get("row_label") or "", c.get("note_ref"), c.get("row_type"),
                        _STATEMENTS.get(c.get("statement_type")) or (
                            "note" if c.get("statement_type") in _NOTE_TYPES else None),
                        c.get("fiscal_year"), c.get("column_header"), c.get("raw_text") or "", c.get("status"),
                        c.get("amount"), c.get("fiscal_year_from")))
    out.sort(key=lambda l: (l.page_number, l.table_index, l.row_index))
    _assign_sides(out)
    return out


def _assign_sides(lines: list[Line]) -> None:
    """Balance-sheet lines above total assets / a liabilities heading are assets. Each line also
    gets the section its last heading names ("NON-CURRENT ASSETS", "CURRENT LIABILITIES").
    A "Sources of funds" heading starts the liabilities and net worth side and an "Application of
    funds" heading the assets side, in whichever order they are printed."""
    side, section = "assets", None
    for line in lines:
        if line.statement != "position":
            continue
        if line.row_type == "heading" and (_SOURCES.match(line.key) or _APPLICATION.match(line.key)):
            side, section = ("liabilities" if _SOURCES.match(line.key) else "assets"), None
            line.side, line.section = side, section
            continue
        if line.row_type == "heading":
            if _NON_CURRENT.search(line.key):
                section = "non_current"
            elif _CURRENT.search(line.key):
                section = "current"
            elif _LIABILITY_HEADING.search(line.key) and not re.search(r"financial", line.key):
                section = None                # e.g. "EQUITY"; "a) Financial liabilities" keeps its section
        line.section = section
        line.side = side
        if _TOTAL_ASSETS.match(line.key) or (line.row_type == "heading" and _LIABILITY_HEADING.search(line.key)):
            side = "liabilities"
            if line.row_type == "heading":
                line.side = side


def _face(lines: list[Line]) -> list[Line]:
    """Statement line items with a non-zero printed figure, one per row."""
    seen, out = set(), []
    for l in lines:
        if l.statement not in ("income", "position") or l.fiscal_year_from != "column":
            continue
        if l.row_type not in ("line_item", "other") or not l.amount:
            continue
        key = (l.page_number, l.table_index, l.row_index)
        if key not in seen:
            seen.add(key)
            out.append(l)
    return out


def _note_tables(lines: list[Line]) -> dict[tuple[int, int], list[Line]]:
    tables: dict[tuple[int, int], list[Line]] = defaultdict(list)
    for l in lines:
        if l.statement == "note":
            tables[(l.page_number, l.table_index)].append(l)
    return tables


# --------------------------------------------------------------------------- planning

def build_plan(case: dict, tmap: TemplateMap, mapping: Mapping) -> Plan:
    notes: list[str] = []
    documents = {d["document_id"]: d for d in case.get("documents", [])}
    with_figures = [p for p in case["periods"] if _has_figures(case, p)]
    # A year whose source prints no unit (and none was given at upload) is not filled: a wrong
    # unit puts every figure off by a factor of 1,000 or 100,000.
    blocked = []
    for p in with_figures:
        doc = documents.get(p["source_document"]) or {}
        if doc.get("unit_assumed"):
            name = doc.get("source_file") or p["source_document"]
            blocked.append({"fiscal_year": p["fiscal_year"], "source_document": p["source_document"],
                            "reason": f"{name} prints no unit (rupees, thousands, lakhs, ...). Give its unit "
                                      f"when uploading it, then run the extraction again."})
    periods = [p for p in with_figures if p["fiscal_year"] not in {b["fiscal_year"] for b in blocked}]
    if len(periods) > len(tmap.value_columns):
        raise ValueError(f"{len(periods)} fiscal years but the template has {len(tmap.value_columns)} columns")
    skipped = [p["fiscal_year"] for p in case["periods"] if p not in with_figures]
    if skipped:
        notes.append(f"Fiscal years without figures in their source were left out: {', '.join(skipped)}")
    notes += [f"FY {b['fiscal_year']} not filled: {b['reason']}" for b in blocked]
    columns = [{"fiscal_year": p["fiscal_year"], "column": col, "basis": p["statement_basis"],
                "source_document": p["source_document"]} for p, col in zip(periods, tmap.value_columns)]

    plan = Plan(columns, {}, [], [], notes, {}, blocked)
    slots: dict[str, dict[str, int]] = defaultdict(dict)      # slot target -> label key -> row
    for col in columns:
        lines = _lines(case, col["source_document"], col["fiscal_year"])
        plan.lines[col["fiscal_year"]] = lines
        # Notes with every row (section headings carry no date), filtered by year where used.
        notes_by_table = _note_tables(_lines(case, col["source_document"], None))
        face = _face(lines)
        derived = _net_of_gross(face, mapping, plan, col["fiscal_year"])
        for line in face:
            if any(p.fullmatch(line.key) for p in mapping.ignore):
                plan.ignored.append({**line.source(), "fiscal_year": col["fiscal_year"], "reason": "ignored by rule"})
                continue
            if derived and line is derived[0]:
                net, gross, target = derived
                if target is None:
                    plan.ignored.append({**line.source(), "fiscal_year": col["fiscal_year"],
                                         "reason": f"net of '{gross.label}' and the printed deductions; "
                                                   f"compared by the Net sales check, not added"})
                    continue
                _place(plan, tmap, mapping, col, Rule(target, "income", []), net, slots, amount=gross.amount - net.amount,
                       rule_text=f"'{gross.label}' {gross.raw_text} less '{net.label}' {net.raw_text} -> {target}")
                continue
            sheet = None
            if line.statement == "position":
                sheet = "Assets" if line.side == "assets" else "Liabilities & NW Recon"
            rule = mapping.rule_for(line.key, line.statement, sheet, line.section)
            if rule is None:
                plan.unmapped.append({**line.source(), "fiscal_year": col["fiscal_year"],
                                      "statement": line.statement, "side": line.side})
                continue
            if rule.special == "fixed_assets":
                _place_fixed_assets(plan, tmap, mapping, col, line, notes_by_table)
                continue
            if rule.expand:
                parts = _expand(line, notes_by_table, mapping, sheet)
                if parts:
                    for part, part_rule in parts:
                        _place(plan, tmap, mapping, col, part_rule, part, slots,
                               via=f"note {part.note_number or part.table_title}")
                    continue
            _place(plan, tmap, mapping, col, rule, line, slots)
    return plan


def _net_of_gross(face: list[Line], mapping: Mapping, plan: Plan, fy: str) -> tuple[Line, Line, str | None] | None:
    """(net line, gross line, target) when the year's profit and loss prints both gross and net sales.
    The net line is not added to gross: with no deduction line of its own, gross minus net goes to
    the deduction row (target); with one (excise printed), target is None and the net line is only
    checked (the "Net sales" check)."""
    cfg = mapping.net_of_gross
    if not cfg:
        return None
    gross_p, net_p, target = _compile(cfg["gross"]), _compile(cfg["net"]), cfg["difference_target"]
    income = [l for l in face if l.statement == "income"]
    gross = [l for l in income if any(p.fullmatch(l.key) for p in gross_p)]
    net = [l for l in income if any(p.fullmatch(l.key) for p in net_p)]
    if len(gross) != 1 or len(net) != 1:
        return None
    printed_deduction = [l for l in income if (r := mapping.rule_for(l.key, "income", None)) and r.target == target]
    if printed_deduction:
        return net[0], gross[0], None                 # the statement prints its own excise / returns line
    if net[0].amount > gross[0].amount:
        plan.notes.append(f"FY {fy}: '{net[0].label}' {net[0].raw_text} is more than '{gross[0].label}' "
                          f"{gross[0].raw_text}; both entered as printed")
        return None
    return net[0], gross[0], target


def _has_figures(case: dict, period: dict) -> bool:
    return any(c["document_id"] == period["source_document"] and c.get("fiscal_year") == period["fiscal_year"]
               and c.get("amount") and c.get("statement_type") in _STATEMENTS for c in case["cells"])


def _target_cell(tmap: TemplateMap, target: str, column: int, slot_label: str | None,
                 slots: dict[str, dict[str, int]]) -> tuple[str, int, str]:
    sheet_name, _, label = (s.strip() for s in target.partition("|"))
    if label.lower().startswith("slot:"):
        parent = label[5:].strip()
        sheet = tmap.sheets[sheet_name]
        parent_row = sheet.row(parent)
        free = sheet.slot_rows.get(parent_row, [])
        taken = slots[target]
        key = label_key(slot_label)
        if key not in taken:
            unused = [r for r in free if r not in taken.values()]
            if not unused:
                raise LookupError(f"no free 'other' row left under {parent!r}")
            taken[key] = unused[0]
        return sheet_name, taken[key], parent
    sheet_name, row = tmap.resolve(target)
    return sheet_name, row, tmap.sheets[sheet_name].labels[row]


def _place(plan: Plan, tmap: TemplateMap, mapping: Mapping, col: dict, rule: Rule, line: Line,
           slots: dict, via: str | None = None, amount: float | None = None, rule_text: str | None = None) -> None:
    value = line.amount if amount is None else amount
    if line.statement == "income" and not rule.signed and value < 0:
        plan.notes.append(f"FY {col['fiscal_year']}: '{line.label}' is printed negative ({line.raw_text}); "
                          f"entered as a positive amount in {rule.target}")
        value = abs(value)
    value *= rule.sign
    try:
        sheet, row, template_label = _target_cell(tmap, rule.target, col["column"], line.label, slots)
    except LookupError as exc:
        plan.unmapped.append({**line.source(), "fiscal_year": col["fiscal_year"], "reason": str(exc)})
        return
    key = (sheet, row, col["column"])
    fill = plan.fills.get(key)
    if fill is None:
        fill = plan.fills[key] = Fill(sheet, row, col["column"], col["fiscal_year"], template_label)
        if "slot:" in rule.target:
            fill.slot_label = line.label
        fill.computed_by_template = (row, col["column"]) not in tmap.sheets[sheet].input_cells
    fill.amount += value
    fill.sources.append({**line.source(), "entered": value})
    text = rule_text or f"'{line.label}' -> {rule.target}" + (f" (from {via})" if via else "")
    fill.rules.append(text)


def _expand(line: Line, notes_by_table: dict, mapping: Mapping, sheet: str | None) -> list[tuple[Line, Rule]]:
    """The line's note, if it ties to the line and every non-zero note line has a rule."""
    tolerance = 1.0
    candidates = []
    for rows in notes_by_table.values():
        title_key = label_key(rows[0].table_title)
        number_match = bool(line.note_ref and rows[0].note_number and line.note_ref.strip() == rows[0].note_number)
        if not (number_match or line.key in title_key):
            continue
        rows = [r for r in rows if r.fiscal_year == line.fiscal_year and r.fiscal_year_from == "column"]
        if not rows:
            continue
        items = [r for r in rows if r.row_type in ("line_item", "other") and r.amount]
        totals = [r for r in rows if r.row_type in ("total", "subtotal") and r.amount is not None]
        total = totals[-1].amount if totals else sum(r.amount for r in items)
        if items and abs(total - line.amount) <= tolerance and abs(sum(r.amount for r in items) - line.amount) <= tolerance:
            candidates.append((not number_match, items))
    if not candidates:
        return []
    candidates.sort(key=lambda c: c[0])                 # note number agreement first
    parts = []
    for item in candidates[0][1]:
        item.statement, item.side, item.section = line.statement, line.side, line.section
        rule = mapping.rule_for(item.key, line.statement, sheet, line.section)
        if rule is None or rule.special:
            return []                                   # one unknown line: keep the face figure
        parts.append((item, rule))
    return parts


def _section(key: str, fa: dict) -> str | None:
    if any(re.fullmatch(p, key) for p in fa.get("cost_section", [])):
        return "cost"
    if any(re.fullmatch(p, key) for p in fa.get("depreciation_section", [])):
        return "depreciation"
    if _CARRYING.fullmatch(key):
        return "carrying"
    return None


def _place_fixed_assets(plan: Plan, tmap: TemplateMap, mapping: Mapping, col: dict, line: Line,
                        notes_by_table: dict) -> None:
    fa = mapping.fixed_assets
    fy = col["fiscal_year"]
    titles = _compile(fa.get("note_title", []))
    skip = _compile(fa.get("skip_columns", []))
    classes = [(c["target"], _compile(c["match"])) for c in fa.get("classes", [])]
    for rows in notes_by_table.values():
        title = label_key(rows[0].table_title)
        if not any(p.search(title) for p in titles):
            continue
        section, picked = None, {"cost": {}, "depreciation": {}}
        for r in sorted(rows, key=lambda r: (r.row_index, r.column_header or "")):
            s = _section(r.key, fa)
            if s:
                section = s
            if section in picked and r.fiscal_year_from == "row_label" and r.fiscal_year == fy:
                head = label_key(r.column_header)
                if any(p.fullmatch(head) for p in skip):
                    continue
                picked[section].setdefault(r.row_index, []).append(r)
        if not picked["cost"]:
            continue
        cost = picked["cost"][max(picked["cost"])]                  # the year's closing row
        dep = picked["depreciation"][max(picked["depreciation"])] if picked["depreciation"] else []
        net = sum(r.amount or 0 for r in cost) - sum(r.amount or 0 for r in dep)
        if abs(net - line.amount) > 1.0:
            plan.notes.append(f"FY {fy}: fixed-asset note '{rows[0].table_title}' (cost less depreciation "
                              f"{net:,.2f}) does not tie to '{line.label}' {line.amount:,.2f}; not used")
            continue
        for r in cost:
            if not r.amount:
                continue
            head = label_key(r.column_header)
            target = next((t for t, ps in classes if any(p.fullmatch(head) for p in ps)), fa["other_target"])
            _place(plan, tmap, mapping, col, Rule(target, "position", []), r, {},
                   rule_text=f"cost of '{r.column_header}' at '{r.label}' (note '{r.table_title}') -> {target}")
        for r in dep:
            if not r.amount:
                continue
            _place(plan, tmap, mapping, col, Rule(fa["depreciation_target"], "position", [], sign=-1), r, {},
                   rule_text=f"accumulated depreciation of '{r.column_header}' at '{r.label}' "
                             f"(note '{r.table_title}') -> {fa['depreciation_target']}, negative")
        return
    _place(plan, tmap, mapping, col, Rule(fa["other_target"], "position", []), line, {},
           rule_text=f"'{line.label}' (net; no fixed-asset note found) -> {fa['other_target']}")
    plan.notes.append(f"FY {fy}: no fixed-asset note tied to '{line.label}'; its net amount was entered in "
                      f"{fa['other_target']} with no accumulated depreciation")
