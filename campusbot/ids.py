"""Student IDs and class names.

Student IDs like 24JUCS224 = batch 24 + college JU + department CS + serial 224.
Class names like "3rd year CSE-B" = year 3, department CSE, section B.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

ID_RE = re.compile(r"^(\d{2})([A-Z]{2})([A-Z]{2,6})(\d{2,4})$")
DEFAULT_DEPT_CODES = {"CS": "CSE"}


@dataclass
class StudentID:
    raw: str  # cleaned, upper case
    batch: int = 0  # 24 = joined in 2024
    college: str = ""
    dept_code: str = ""
    dept: str = ""
    year: int = 0  # current year of study (1-4), 0 if unknown

    @property
    def parsed(self) -> bool:
        return bool(self.dept_code)


def clean_id(text: str) -> str:
    return re.sub(r"[\s\-_/.]", "", (text or "").upper())


def year_of_batch(batch: int, today: date | None = None) -> int:
    """Academic years start in July: a 2024 batch is in year 3 from July 2026."""
    today = today or date.today()
    y = (today.year % 100) - batch + (1 if today.month >= 7 else 0)
    return y if 1 <= y <= 5 else 0


def looks_like_id(text: str) -> bool:
    t = clean_id(text)
    if ID_RE.match(t):
        return True
    # other colleges' roll numbers (21A91A0507): one word only, so "2024 cia 1 timetable" is still a search
    if re.search(r"\s", (text or "").strip()):
        return False
    return (8 <= len(t) <= 14 and t[:2].isdigit() and any(c.isalpha() for c in t)
            and sum(c.isdigit() for c in t) >= 4 and t.isalnum())


def parse_id(text: str, dept_codes: dict[str, str] | None = None, today: date | None = None) -> StudentID:
    t = clean_id(text)
    m = ID_RE.match(t)
    if not m:
        return StudentID(t)
    codes = {**DEFAULT_DEPT_CODES, **{k.upper(): v.upper() for k, v in (dept_codes or {}).items()}}
    batch = int(m.group(1))
    code = m.group(3)
    dept = codes.get(code)
    if dept is None and len(code) > 2 and code[1:] in codes:  # TCS / LCS / RAIML: a letter before a known code
        dept = codes[code[1:]]
    return StudentID(t, batch, m.group(2), code, dept or code, year_of_batch(batch, today))


# --------------------------------------------------------------------------- classes

_ORD = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5}
_FILLER = {"year", "yr", "sec", "section", "st", "nd", "rd", "th", "class", "and", "of"}


@dataclass(frozen=True)
class Klass:
    dept: str
    year: int = 0
    section: str = ""

    @property
    def label(self) -> str:
        """'3rd year CSE-B' (or 'CSE' for a whole department)."""
        if not self.year:
            return self.dept
        sec = f"-{self.section}" if self.section else ""
        return f"{_ORD.get(self.year, f'{self.year}th')} year {self.dept}{sec}"

    @property
    def key(self) -> str:
        return f"{self.dept}-{self.year}-{self.section}" if self.year else self.dept


def parse_class(text: str) -> Klass | None:
    """'3rd year CSE-B', 'CSE-3B', '3 CSE B', 'CSE III B', 'cse' -> Klass. None if no department found."""
    t = (text or "").strip()
    if not t:
        return None
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", t, flags=re.I)
    s = re.sub(r"[-_/,.]", " ", s)
    s = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)  # CSE3B -> CSE 3 B
    toks = s.split()
    year, section, dept = 0, "", ""
    for tok in toks:
        low = tok.lower()
        if low in _FILLER:
            continue
        if low.isdigit() and 1 <= int(low) <= 5 and not year:
            year = int(low)
        elif low in _ROMAN and not year and dept:
            year = _ROMAN[low]
        elif len(tok) == 1 and tok.isalpha():
            section = tok.upper()
        elif tok.isalpha() and not dept:
            dept = tok.upper()
    if not dept:
        return None
    return Klass(dept, year, section if year else "")
