"""Beaten distances (spec 7.5) and pounds per length."""

from __future__ import annotations

import re

from racepred.config import cfg

WORDS = {"nse": 0.05, "shd": 0.1, "sht-hd": 0.1, "hd": 0.2, "snk": 0.25, "nk": 0.3, "dht": 0.0}
FRACS = {"½": 0.5, "¼": 0.25, "¾": 0.75}


def parse_margin(text: object, cap: float | None = None) -> float | None:
    cap = float(cfg("features", "beaten_lengths_cap")) if cap is None else cap
    if text is None:
        return None
    s = str(text).strip().lower()
    if not s or s == "-":
        return None
    if s in WORDS:
        return WORDS[s]
    if s == "dist":
        return cap
    m = re.match(r"^(\d+)?([½¼¾])?$", s)
    if m and any(m.groups()):
        whole = float(m.group(1)) if m.group(1) else 0.0
        return min(whole + (FRACS[m.group(2)] if m.group(2) else 0.0), cap)
    try:
        return min(float(s), cap)
    except ValueError:
        return None


def cumulative_beaten(margins: list[object], cap: float | None = None) -> list[float | None]:
    """Sum per runner margins (in finishing order) to lengths behind the winner, capped."""
    cap = float(cfg("features", "beaten_lengths_cap")) if cap is None else cap
    out: list[float | None] = []
    total = 0.0
    for i, m in enumerate(margins):
        if i == 0:
            out.append(0.0)
            continue
        v = parse_margin(m, cap)
        if v is None:
            out.append(None)
            continue
        total += v
        out.append(min(total, cap))
    return out


def lb_per_length(code: str, distance_f: float) -> float:
    if code == "flat":
        if distance_f <= 6:
            return 3.0
        if distance_f <= 8:
            return 2.5
        if distance_f <= 10:
            return 2.0
        if distance_f <= 12:
            return 1.75
        return 1.5
    return 1.5 if distance_f <= 20 else 1.25
