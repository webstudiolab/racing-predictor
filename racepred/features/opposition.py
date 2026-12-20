"""Opposition features (spec 8.4)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg


def opposition_features(F: pd.DataFrame, H: pd.DataFrame) -> pd.DataFrame:
    """F sorted by horse/date; H holds horse features (for the decay-weighted race strength)."""
    window = float(cfg("features", "collateral_window_lengths"))
    last_n = int(cfg("features", "collateral_last_races"))
    out = pd.DataFrame(index=F.index)
    g = F.groupby("horse_id", sort=False)
    l1_ok = g["date"].shift(1) < F["date"]
    out["o_last_race_strength"] = g["race_strength"].shift(1).where(l1_ok)
    out["o_race_strength_decay"] = H["_race_strength_decay"]

    # Each runner row's next run (same horse): when this horse is someone's rival.
    nxt_date = g["date"].shift(-1)
    nxt_won = g["won"].shift(-1)
    base = pd.DataFrame(
        {
            "row": np.arange(len(F)),
            "race_id": F["race_id"].to_numpy(),
            "btn": F["beaten_lengths"].astype(float).to_numpy(),
            "next_date": nxt_date.to_numpy(),
            "next_won": nxt_won.astype(float).to_numpy(),
        }
    )
    # Lead dates: the dates of this horse's next 1..N runs (the targets for which this race is in the last N).
    leads = np.column_stack(
        [g["date"].shift(-k).to_numpy(dtype="datetime64[ns]") for k in range(1, last_n + 1)]
    )
    fin = base[~np.isnan(base["btn"])]
    runs_k = np.zeros((len(F), last_n))
    wins_k = np.zeros((len(F), last_n))
    race_ids = fin["race_id"].unique()
    for chunk in np.array_split(race_ids, max(1, len(race_ids) // 20000)):
        part = fin[fin["race_id"].isin(chunk)]
        pairs = part.merge(part, on="race_id", suffixes=("", "_r"))
        pairs = pairs[(pairs["row"] != pairs["row_r"]) & ((pairs["btn"] - pairs["btn_r"]).abs() <= window)]
        pairs = pairs[pairs["next_date_r"].notna() & pairs["next_won_r"].notna()]
        if pairs.empty:
            continue
        rows = pairs["row"].to_numpy()
        nd = pairs["next_date_r"].to_numpy(dtype="datetime64[ns]")
        nw = pairs["next_won_r"].to_numpy(dtype=float)
        for k in range(last_n):
            lead = leads[rows, k]
            ok = ~np.isnat(lead) & (nd < lead)
            np.add.at(runs_k[:, k], rows[ok], 1.0)
            np.add.at(wins_k[:, k], rows[ok], nw[ok])
    total_runs = np.zeros(len(F))
    total_wins = np.zeros(len(F))
    for k in range(1, last_n + 1):
        ok = (g["date"].shift(k) < F["date"]).to_numpy()
        r = pd.Series(runs_k[:, k - 1], index=F.index).groupby(F["horse_id"], sort=False).shift(k).to_numpy()
        w = pd.Series(wins_k[:, k - 1], index=F.index).groupby(F["horse_id"], sort=False).shift(k).to_numpy()
        total_runs += np.where(ok, np.nan_to_num(r), 0)
        total_wins += np.where(ok, np.nan_to_num(w), 0)
    out["o_collateral_runs"] = total_runs
    out["o_collateral_rate"] = (total_wins + 0.1 * 5) / (total_runs + 5)
    return out
