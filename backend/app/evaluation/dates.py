"""Finds dates in text however they are written or spoken, so grounding never depends on one exact phrase.

Numeric dates are read the US way, month first. Two-digit years are ignored because the century would be a guess.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = "january february march april may june july august september october november december".split()
_ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_ORDINALS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth "
             "seventeenth eighteenth nineteenth").split()

_below_100 = {w: i for i, w in enumerate(_ONES, 1)} | _TENS
_below_100 |= {f"{t} {o}": n + i for t, n in _TENS.items() for i, o in enumerate(_ONES[:9], 1)}
_days = {w: n for w, n in _below_100.items() if n <= 31} | {o: i for i, o in enumerate(_ORDINALS, 1)} | {"twentieth": 20, "thirtieth": 30}
_days |= {f"{t} {o}": n + i for t, n in (("twenty", 20), ("thirty", 30)) for i, o in enumerate(_ORDINALS[:9], 1) if n + i <= 31}
_years = {f"{c} {w}": base + n for c, base in (("nineteen", 1900), ("twenty", 2000)) for w, n in _below_100.items() if n >= 10}
_years |= {f"nineteen {o} {w}": 1900 + i for o in ("oh", "o") for i, w in enumerate(_ONES[:9], 1)}
_years |= {"two thousand": 2000} | {f"two thousand {a}{w}": 2000 + n for a in ("", "and ") for w, n in _below_100.items()}


def _any(words: dict[str, int]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_MONTH = "(?P<month>" + "|".join(f"{m[:3]}(?:{m[3:]})?" if m != "september" else "sept?(?:ember)?" for m in MONTHS) + ")"
_DAY = rf"(?:the )?(?P<day>\d{{1,2}}(?:st|nd|rd|th)?|{_any(_days)})"
_YEAR = rf"(?P<year>(?:19|20)\d\d|{_any(_years)})"
_PATTERNS = [re.compile(p) for p in (
    r"\b(?P<year>(?:19|20)\d\d)[-/](?P<month>\d{1,2})[-/](?P<day>\d{1,2})\b",
    r"\b(?P<month>\d{1,2})[-/](?P<day>\d{1,2})[-/](?P<year>(?:19|20)\d\d)\b",
    rf"\b{_MONTH} {_DAY} (?:of |in )?{_YEAR}\b",
    rf"\b{_DAY} (?:of )?{_MONTH} (?:of |in )?{_YEAR}\b")]


def _number(text: str, words: dict[str, int]) -> int:
    return words[text] if text in words else int(re.sub(r"\D", "", text))


def dates_in(text: str) -> set[str]:
    """Every full date mentioned, as YYYY-MM-DD."""
    lowered = text.lower()
    spoken = re.sub(r"\s+", " ", re.sub(r"[,.\-]", " ", lowered))
    found = set()
    for i, pattern in enumerate(_PATTERNS):
        for m in pattern.finditer(lowered if i < 2 else spoken):
            month = int(m["month"]) if m["month"].isdigit() else [x[:3] for x in MONTHS].index(m["month"][:3]) + 1
            try:
                found.add(date(_number(m["year"], _years), month, _number(m["day"], _days)).isoformat())
            except ValueError:
                continue  # not a real date, such as February 31
    return found
