"""Name normalisation for matching when IDs are missing (spec 7.7)."""

from __future__ import annotations

import re


def normalise_name(name: object) -> str:
    if name is None:
        return ""
    s = str(name).lower()
    s = re.sub(r"\([a-z]{2,4}\)", " ", s)
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()
