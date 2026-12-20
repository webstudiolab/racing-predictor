"""Within race z scores and ranks (spec 8.8)."""

from __future__ import annotations

import numpy as np
import pandas as pd

WITHIN = [
    "h_form_decay", "h_rpr_decay", "h_rpr_best_365", "h_ts_decay", "h_or", "h_weight_lbs",
    "o_race_strength_decay", "j_sr_90", "t_sr_30", "h_lbs_behind_decay",
]  # fmt: skip
LOWER_IS_BETTER = {"h_lbs_behind_decay"}


def within_race_features(X: pd.DataFrame, race_id: pd.Series) -> pd.DataFrame:
    out = pd.DataFrame(index=X.index)
    for name in WITHIN:
        if name not in X.columns:
            continue
        v = X[name].astype(float)
        grp = v.groupby(race_id)
        mean = grp.transform("mean")
        std = grp.transform("std", ddof=0)
        out[f"{name}_z"] = ((v - mean) / std.where(std > 0)).astype(float)
        asc = name in LOWER_IS_BETTER
        r = grp.rank(method="average", ascending=not asc)
        n = grp.transform("count")
        out[f"{name}_rank"] = np.where(
            n > 1, (r - 1) / (n - 1).where(n > 1), np.where(v.notna(), 1.0, np.nan)
        )
    return out
