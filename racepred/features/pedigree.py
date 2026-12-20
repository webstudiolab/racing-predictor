"""Pedigree features (spec 8.7): sire progeny records, annual snapshot, horses with < 3 previous runs."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.features.common import shrunk_ae, shrunk_rate, window_sums
from racepred.features.context import dist_band


def pedigree_features(F: pd.DataFrame, H: pd.DataFrame, k: float) -> pd.DataFrame:
    out = pd.DataFrame(index=F.index)
    eligible = H["h_runs_total"] < 3
    X = pd.DataFrame(
        {
            "sire_id": F["sire_id"],
            "gg": F["going_group"].map({"firm_good": 0, "soft_heavy": 1, "aw": 2}),
            "db": dist_band(F["distance_f"]),
            "date": F["date"],
            "one": 1,
        },
        index=F.index,
    )
    X["end"] = pd.to_datetime(F["date"].dt.year.astype(str) + "-01-01")
    res = F["has_result"]
    ev = X[res].assign(
        run=1.0, win=F.loc[res, "won"].astype(float), exp=F.loc[res, "mkt_p"].astype(float).fillna(0.0)
    )
    if ev.empty:
        for c in ("p_sire_going_ae", "p_sire_dist_ae", "p_sire_ftout_sr"):
            out[c] = np.nan
        return out
    going = window_sums(ev, X, ["sire_id", "gg"], ["win", "exp"], None, "end")
    dist = window_sums(ev, X, ["sire_id", "db"], ["win", "exp"], None, "end")
    debut = ev[(H.loc[ev.index, "h_runs_total"] == 0).to_numpy()]
    d = window_sums(debut, X, ["sire_id"], ["run", "win"], None, "end")
    prior = window_sums(debut, X, ["one"], ["run", "win"], None, "end")
    prior_rate = (prior["win"] / prior["run"].where(prior["run"] > 0)).fillna(0.1)
    out["p_sire_going_ae"] = shrunk_ae(going["win"], going["exp"], k).where(eligible)
    out["p_sire_dist_ae"] = shrunk_ae(dist["win"], dist["exp"], k).where(eligible)
    out["p_sire_ftout_sr"] = shrunk_rate(d["win"], d["run"], prior_rate, k).where(eligible)
    return out
