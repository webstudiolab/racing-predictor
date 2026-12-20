"""Weight parsing (spec 7.3)."""

from __future__ import annotations


def parse_weight_lbs(text: object) -> int | None:
    if text is None:
        return None
    s = str(text).strip()
    if "-" in s:
        st, lb = s.split("-", 1)
        try:
            return int(st) * 14 + int(lb)
        except ValueError:
            return None
    try:
        v = float(s)
    except ValueError:
        return None
    return int(v) if v > 0 else None
