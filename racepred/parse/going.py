"""Going normalisation (spec 7.4)."""

from __future__ import annotations

import re

TURF = {
    "hard": 1.0,
    "firm": 2.0,
    "good to firm": 3.0,
    "good": 4.0,
    "good to yielding": 4.5,
    "good to soft": 5.0,
    "yielding": 5.0,
    "yielding to soft": 5.5,
    "soft": 6.0,
    "soft to heavy": 7.0,
    "heavy": 8.0,
}
AW = {"fast": 1.0, "standard to fast": 2.0, "standard": 3.0, "standard to slow": 4.0, "slow": 5.0}

UNKNOWN_SEEN: set[str] = set()


def normalise_going(text: object) -> str:
    if text is None:
        return ""
    s = str(text).split("(")[0]
    return re.sub(r"\s+", " ", s).strip().lower()


def going_index(text: object, surface: str | None = None) -> float | None:
    g = normalise_going(text)
    if not g:
        return None
    if surface == "AW":
        val = AW.get(g)
    else:
        val = TURF.get(g)
        if val is None and surface is None:
            val = AW.get(g)
    if val is None:
        UNKNOWN_SEEN.add(g)
    return val


def going_group(index: float | None, surface: str | None) -> str | None:
    if surface == "AW":
        return "aw"
    if index is None:
        return None
    return "firm_good" if index <= 4.5 else "soft_heavy"
