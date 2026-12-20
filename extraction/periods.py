"""Deterministic normalisation of printed periods, units and currencies.

Nepal's fiscal year runs from 1 Shrawan to the last day of Ashadh (mid-July to mid-July),
so "FY 2081/82" ends on 31/32 Ashadh 2082. The model transcribes periods exactly as printed
("32 Ashadh 2082", "F.Y. 2081-82", "3/31/2081", "16 July 2025"); this module maps them to
one canonical fiscal year label, "2081/82", without any model involvement.

Rules:
- An explicit fiscal year ("F.Y. 2082-83", "2081/82", "2081/2082", "082-083") wins.
- A Bikram Sambat date maps to the fiscal year it closes or falls in. "1 Shrawan Y" is an
  opening balance date: it equals the closing position of FY (Y-1)/Y and is mapped there.
- Numeric BS dates (month 1 = Baisakh, 3 = Ashadh) are read day-first or month-first;
  when both readings are possible and give different fiscal years, the result is None.
- A Gregorian date is used only when no BS date is printed. Dates up to 17 July close the
  fiscal year that ends that July.
- Anything else returns None: a period is never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Bikram Sambat months, Baisakh = 1 ... Chaitra = 12, with common spellings.
_BS_MONTHS = {
    1: ("baisakh", "baishakh", "vaisakh", "vaishakh", "baisak"),
    2: ("jestha", "jeth", "jyeshtha", "jesth"),
    3: ("ashadh", "ashad", "asadh", "asar", "aasadh", "aashadh", "aashad", "asahd", "ashar", "asad"),
    4: ("shrawan", "shravan", "srawan", "sharwan", "saun", "sawan", "shrwan"),
    5: ("bhadra", "bhadau", "bhadrapad"),
    6: ("ashwin", "asoj", "aswin", "ashoj"),
    7: ("kartik", "kartika"),
    8: ("mangsir", "marga", "mansir", "mangshir"),
    9: ("poush", "paush", "push", "pus"),
    10: ("magh",),
    11: ("falgun", "phalgun", "fagun"),
    12: ("chaitra", "chait", "chaitr"),
}
_BS_MONTH_OF = {name: m for m, names in _BS_MONTHS.items() for name in names}
_AD_MONTHS = {name: i for i, names in enumerate(
    [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
     ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
     ("oct", "october"), ("nov", "november"), ("dec", "december")], start=1) for name in names}

_FY = re.compile(r"(?<!\d)(2\d{3})\s*[/\-–]\s*(\d{2}|2\d{3})(?![\d/\-]|\.\d)")
# "082-083" / "082/83": BS years written without the leading "2" (a leading zero marks them as
# BS 20xx). Two-digit forms such as "21/22" are not read: they are also used for AD years.
_FY_SHORT = re.compile(r"(?<![\d/.\-])0([6-9]\d)\s*[/\-–]\s*0?(\d{2})(?![\d/\-]|\.\d)")
_WORD_DATE = re.compile(r"(?i)(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s.,\-]+([A-Za-z]+)[\s.,\-]+(\d{4})(?!\d)")
_WORD_DATE_US = re.compile(r"(?i)([A-Za-z]+)[\s.]+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)")
_NUM_DATE_YLAST = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(?!\d)")
_NUM_DATE_YFIRST = re.compile(r"(?<!\d)(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})(?!\d)")
_BS_MIN_YEAR = 2060   # BS 2060 = AD 2003; four-digit years below this are read as AD


def _label(start: int) -> str:
    return f"{start}/{(start + 1) % 100:02d}"


def _fy_of_bs(year: int, month: int, day: int) -> str:
    if month == 4 and day == 1:             # 1 Shrawan: opening = previous year's closing
        return _label(year - 1)
    return _label(year) if month >= 4 else _label(year - 1)


def _fy_of_ad(year: int, month: int, day: int) -> str:
    # 1 Shrawan falls on 16-17 July; a date up to 17 July closes the year ending that July.
    return _label(year + 57) if (month, day) > (7, 17) else _label(year + 56)


@dataclass(frozen=True)
class Period:
    fiscal_year: str        # canonical "2081/82"
    source: str             # "fiscal_year" | "bs_date" | "ad_date"


def parse_period(text: str | None) -> Period | None:
    """Map a printed period or date to its Nepali fiscal year, or None if not determinable."""
    if not text:
        return None
    s = " ".join(str(text).split())

    for m in _FY.finditer(s):
        start, end = int(m.group(1)), m.group(2)
        end_full = int(end) if len(end) == 4 else (start // 100) * 100 + int(end)
        if end_full == start + 1 or (len(end) == 2 and int(end) == (start + 1) % 100):
            return Period(_label(start), "fiscal_year")
    for m in _FY_SHORT.finditer(s):
        start, end = 2000 + int(m.group(1)), int(m.group(2))
        if end == (start + 1) % 100:
            return Period(_label(start), "fiscal_year")

    bs = _bs_from_words(s) or _bs_from_numbers(s)
    if bs:
        return Period(bs, "bs_date")
    ad = _ad_date(s)
    return Period(ad, "ad_date") if ad else None


def fiscal_year(text: str | None) -> str | None:
    p = parse_period(text)
    return p.fiscal_year if p else None


def _bs_from_words(s: str) -> str | None:
    for m in _WORD_DATE.finditer(s):
        day, word, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        if word in _BS_MONTH_OF and year >= _BS_MIN_YEAR and 1 <= day <= 32:
            return _fy_of_bs(year, _BS_MONTH_OF[word], day)
    return None


def _bs_from_numbers(s: str) -> str | None:
    for m in _NUM_DATE_YLAST.finditer(s):
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year >= _BS_MIN_YEAR:
            return _numeric_bs(year, a, b)
    for m in _NUM_DATE_YFIRST.finditer(s):
        year, a, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year >= _BS_MIN_YEAR:
            return _numeric_bs(year, b, a)          # yyyy/mm/dd: second part is the month
    return None


def _numeric_bs(year: int, a: int, b: int) -> str | None:
    """a/b are day/month in unknown order. Every valid reading must agree."""
    readings = {_fy_of_bs(year, month, day) for day, month in ((a, b), (b, a))
                if 1 <= month <= 12 and 1 <= day <= 32}
    return readings.pop() if len(readings) == 1 else None


def _ad_date(s: str) -> str | None:
    for m in _WORD_DATE.finditer(s):
        day, word, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        if word in _AD_MONTHS and 1990 <= year < _BS_MIN_YEAR and 1 <= day <= 31:
            return _fy_of_ad(year, _AD_MONTHS[word], day)
    for m in _WORD_DATE_US.finditer(s):
        word, day, year = m.group(1).lower(), int(m.group(2)), int(m.group(3))
        if word in _AD_MONTHS and 1990 <= year < _BS_MIN_YEAR and 1 <= day <= 31:
            return _fy_of_ad(year, _AD_MONTHS[word], day)
    return None


# --------------------------------------------------------------------------- units and currency

_UNIT_WORDS = (
    (re.compile(r"(?i)\bbillions?\b|\bbn\b"), 1_000_000_000),
    (re.compile(r"(?i)\bcrores?\b|\bcr\.?(?=\s|$|\))"), 10_000_000),
    (re.compile(r"(?i)\bmillions?\b|\bmn\b"), 1_000_000),
    (re.compile(r"(?i)\blakhs?\b|\blacs?\b"), 100_000),
    (re.compile(r"(?i)(?<![\d,.])'?\s?000'?s?\b|\bthousands?\b"), 1_000),
)
_CURRENCY_WORDS = (
    (re.compile(r"(?i)\bnpr\b|\bnrs\b|n\.rs|रु|nepalese rupee|nepali rupee"), "NPR"),
    (re.compile(r"(?i)\binr\b|indian rupee|₹"), "INR"),
    (re.compile(r"(?i)\busd\b|us\s?\$|us dollar"), "USD"),
    # In Nepali statements a bare "Rs." means Nepalese rupees.
    (re.compile(r"(?i)\brs\b\.?|\brupees?\b"), "NPR"),
)


# Units a person can give for a document that prints none (e.g. a provisional sheet in lakhs).
UNIT_CHOICES = {"rupees": 1, "thousands": 1_000, "lakhs": 100_000, "millions": 1_000_000, "crores": 10_000_000}


def unit_multiplier(text: str | None) -> int | None:
    """Scale stated in a unit or header text: 1 for plain currency, 1000 for '000, etc."""
    if not text:
        return None
    for pattern, factor in _UNIT_WORDS:
        if pattern.search(text):
            return factor
    return 1 if currency_code(text) else None


def currency_code(text: str | None) -> str | None:
    if not text:
        return None
    for pattern, code in _CURRENCY_WORDS:
        if pattern.search(text):
            return code
    return None


# --------------------------------------------------------------------------- statement basis in headers

_BASIS_WORDS = (
    (re.compile(r"(?i)\bun-?\s?audited\b"), "unaudited"),
    (re.compile(r"(?i)(?<!un)(?<!un-)(?<!un )\baudited\b"), "audited"),
    (re.compile(r"(?i)\bprovisional\b"), "provisional"),
    (re.compile(r"(?i)\bprojected\b|\bprojections?\b|\bforecasts?\b|\bforecasted\b|\bbudget(ed)?\b|\bestimated\b"),
     "projected"),
)


def header_basis(text: str | None) -> str | None:
    """Statement basis printed in a column header ("083-084 | Projected"), or None.
    None as well when the header names more than one basis ("Provisional/Projected")."""
    if not text:
        return None
    found = {basis for pattern, basis in _BASIS_WORDS if pattern.search(text)}
    return found.pop() if len(found) == 1 else None


def normalise_company(name: str | None) -> str:
    """Comparison key for company names: case, punctuation and legal suffixes ignored."""
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    s = re.sub(r"\b(pvt|private|ltd|limited|p|plc|inc|co|company|the)\b", " ", s)
    return "".join(s.split())
