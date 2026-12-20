"""Odds parsing (spec 7.1)."""

from __future__ import annotations

import math
import re

_RE = re.compile(r"^(?P<body>.*?)\s*(?P<fav>JF|CF|F|J|C)?$", re.IGNORECASE)
_FRAC_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)$")
_EVENS = {"evs", "evens"}


def parse_odds(text: object) -> tuple[float | None, bool]:
    """Return (decimal odds or None, favourite marker present)."""
    if text is None:
        return None, False
    if isinstance(text, (int, float)):
        if isinstance(text, float) and math.isnan(text):
            return None, False
        return (float(text) if text > 1 else None), False
    s = str(text).strip()
    if not s:
        return None, False
    if s.lower() in _EVENS:
        return 2.0, False
    m = _RE.match(s)
    body, fav = (m.group("body"), m.group("fav")) if m else (s, None)
    if fav and not body:
        return None, False
    is_fav = bool(fav)
    low = body.strip().lower()
    if low in _EVENS:
        return 2.0, is_fav
    fm = _FRAC_RE.match(low)
    if fm:
        den = float(fm.group(2))
        if den == 0:
            return None, is_fav
        return round(1.0 + float(fm.group(1)) / den, 4), is_fav
    try:
        val = float(low)
    except ValueError:
        return None, False
    return (val if val > 1 else None), is_fav


def to_decimal(text: object) -> float | None:
    return parse_odds(text)[0]
