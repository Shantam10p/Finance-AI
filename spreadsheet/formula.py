"""A small evaluator for the template's own formulas, used only to check a filled workbook.

openpyxl writes formulas but does not calculate them (Excel recalculates on opening). To
verify a fill before anyone opens it (does the balance sheet balance, does profit after tax
match the document), the totals are computed here.

Supported: numbers, percentages, + - * / and unary minus, parentheses, cell references
(with sheet names and $), and SUM over cells and ranges. Anything else (IF, OR, ...) raises
Unsupported, and the check that needed it is reported as not evaluated, never guessed.
Blank and text cells count as 0, as in Excel's SUM.
"""

from __future__ import annotations

import re

from openpyxl.utils import column_index_from_string

_TOKEN = re.compile(r"""
    \s*(?:
      (?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
    | (?P<ref>(?:(?:'(?P<qs>[^']+)'|(?P<s>[A-Za-z_][\w.]*))!)?\$?(?P<col>[A-Z]{1,3})\$?(?P<row>\d+)(?![\w(]))
    | (?P<func>[A-Za-z]+)\s*\(
    | (?P<op>[-+*/(),:%])
    )""", re.VERBOSE)


class Unsupported(ValueError):
    pass


def _tokens(formula: str) -> list[tuple[str, object]]:
    out, pos, s = [], 0, formula.lstrip("=")
    while pos < len(s):
        if s[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(s, pos)
        if not m or m.end() == pos:
            raise Unsupported(f"cannot read formula at {s[pos:pos + 12]!r}")
        if m.group("num"):
            out.append(("num", float(m.group("num"))))
        elif m.group("ref"):
            out.append(("ref", (m.group("qs") or m.group("s"), column_index_from_string(m.group("col")),
                                int(m.group("row")))))
        elif m.group("func"):
            out.append(("func", m.group("func").upper()))
        else:
            out.append(("op", m.group("op")))
        pos = m.end()
    return out


class Evaluator:
    """Evaluates cells of an openpyxl workbook loaded with formulas (not data_only)."""

    def __init__(self, workbook):
        self.wb = workbook
        self._cache: dict[tuple[str, int, int], float] = {}
        self._active: set[tuple[str, int, int]] = set()

    def value(self, sheet: str, row: int, col: int) -> float:
        key = (sheet, row, col)
        if key in self._cache:
            return self._cache[key]
        if key in self._active:
            raise Unsupported(f"circular reference at {sheet}!{row},{col}")
        self._active.add(key)
        try:
            raw = self.wb[sheet].cell(row, col).value
            if isinstance(raw, str) and raw.startswith("="):
                result = _Parser(_tokens(raw), self, sheet).parse()
            elif isinstance(raw, bool):
                result = float(raw)
            elif isinstance(raw, (int, float)):
                result = float(raw)
            else:
                result = 0.0                       # blank or text
        finally:
            self._active.discard(key)
        self._cache[key] = result
        return result


class _Parser:
    def __init__(self, tokens, ev: Evaluator, sheet: str):
        self.t, self.i, self.ev, self.sheet = tokens, 0, ev, sheet

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, kind=None, value=None):
        tok = self.peek()
        if tok[0] is None or (kind and tok[0] != kind) or (value and tok[1] != value):
            raise Unsupported(f"unexpected {tok!r}")
        self.i += 1
        return tok

    def parse(self) -> float:
        v = self.expr()
        if self.i != len(self.t):
            raise Unsupported(f"unexpected {self.peek()!r}")
        return v

    def expr(self) -> float:
        v = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            v = v + self.term() if op == "+" else v - self.term()
        return v

    def term(self) -> float:
        v = self.factor()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            rhs = self.factor()
            if op == "/" and rhs == 0:
                raise Unsupported("division by zero")
            v = v * rhs if op == "*" else v / rhs
        return v

    def factor(self) -> float:
        if self.peek() in (("op", "-"), ("op", "+")):
            sign = -1.0 if self.take()[1] == "-" else 1.0
            return sign * self.factor()
        v = self.primary()
        while self.peek() == ("op", "%"):
            self.take()
            v /= 100.0
        return v

    def _cell(self, ref) -> tuple[str, int, int]:
        sheet, col, row = ref
        return (sheet or self.sheet, row, col)

    def primary(self) -> float:
        kind, val = self.peek()
        if kind == "num":
            self.take()
            return val
        if kind == "ref":
            self.take()
            if self.peek() == ("op", ":"):
                raise Unsupported("range outside SUM")
            return self.ev.value(*self._cell(val))
        if kind == "func":
            self.take()
            if val != "SUM":
                raise Unsupported(f"function {val}")
            total = 0.0
            while True:
                total += self.sum_arg()
                if self.peek() == ("op", ","):
                    self.take()
                    continue
                self.take("op", ")")
                return total
        if (kind, val) == ("op", "("):
            self.take()
            v = self.expr()
            self.take("op", ")")
            return v
        raise Unsupported(f"unexpected {kind} {val!r}")

    def sum_arg(self) -> float:
        kind, val = self.peek()
        if kind == "ref" and self.i + 1 < len(self.t) and self.t[self.i + 1] == ("op", ":"):
            start = self._cell(self.take()[1])
            self.take("op", ":")
            end = self._cell(self.take("ref")[1])
            sheet, (r0, c0), (r1, c1) = start[0], start[1:], end[1:]
            return sum(self.ev.value(sheet, r, c) for r in range(min(r0, r1), max(r0, r1) + 1)
                       for c in range(min(c0, c1), max(c0, c1) + 1))
        return self.expr()
