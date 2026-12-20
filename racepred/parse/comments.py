"""Running style score from in running comments (spec 7.6)."""

from __future__ import annotations

import re

PHRASES: list[tuple[int, tuple[str, ...]]] = [
    (1, ("made all", "made most", "led", "set pace", "soon led")),
    (2, ("prominent", "tracked leader", "tracked leaders", "chased leader", "pressed leader", "with leader")),
    (3, ("midfield", "mid-division", "in touch", "tracked")),
    (4, ("held up", "towards rear", "in rear", "behind")),
    (5, ("slowly away", "dwelt", "missed break")),
]


def style_score(comment: object) -> float | None:
    """First matching phrase by position in the comment; ties on position go to the earlier table row.

    Phrases are matched against the comment in the table order given in the spec: the first
    group (in score order) with any phrase present wins. `last` scores 5 only at the start.
    """
    if comment is None:
        return None
    c = str(comment).lower().strip()
    if not c or c == "nan":
        return None
    for score, phrases in PHRASES:
        if any(re.search(rf"\b{re.escape(p)}\b", c) for p in phrases):
            return float(score)
    if re.match(r"last\b", c):
        return 5.0
    return None
