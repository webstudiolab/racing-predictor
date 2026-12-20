"""Distance parsing (spec 7.2). Returns yards."""

from __future__ import annotations

import re

_RE = re.compile(r"^(?:(\d+)m)?\s*(?:(\d+)?(½)?f)?\s*(?:(\d+)y)?$")


def parse_distance_yards(text: object) -> int | None:
    if text is None:
        return None
    s = str(text).strip().lower().replace(" ", "")
    if not s:
        return None
    m = _RE.match(s)
    if not m or not any(m.groups()):
        return None
    miles, furlongs, half, yards = m.groups()
    total = 0
    total += int(miles) * 1760 if miles else 0
    total += int(furlongs) * 220 if furlongs else 0
    total += 110 if half else 0
    total += int(yards) if yards else 0
    return total or None


def distance_yards(dist_text: object = None, dist_y: object = None, dist_f: object = None) -> int | None:
    """Prefer numeric yards, then numeric furlongs, then parse the text form."""
    for value, factor in ((dist_y, 1.0), (dist_f, 220.0)):
        try:
            if value is not None and str(value).strip() not in ("", "nan", "None"):
                v = float(str(value).rstrip("f"))
                if v > 0:
                    return int(round(v * factor))
        except ValueError:
            pass
    return parse_distance_yards(dist_text)
