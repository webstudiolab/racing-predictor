"""Jockey and trainer features (spec 8.5). Rates are per code, so `prior` is that code's strike rate."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.features.common import shrunk_ae, shrunk_rate, window_sums


def _windowed(
    F: pd.DataFrame, ev: pd.DataFrame, keys: list[str], days: int, values: list[str]
) -> pd.DataFrame:
    tg = F[keys + ["date"]].copy()
    tg["start"] = F["date"] - pd.Timedelta(days=days)
    return window_sums(ev, tg, keys, values, "start", "date")


def people_features(F: pd.DataFrame, H: pd.DataFrame, k: float) -> pd.DataFrame:
    windows = [int(w) for w in cfg("features", "people_windows_days")]
    long_break = int(cfg("features", "long_break_days"))
    out = pd.DataFrame(index=F.index)
    res = F["has_result"]
    ev = F.loc[res, ["jockey_id", "trainer_id", "course_id", "code_id", "horse_id", "date"]].copy()
    ev["run"] = 1.0
    ev["win"] = F.loc[res, "won"].astype(float)
    ev["exp"] = F.loc[res, "mkt_p"].astype(float).fillna(0.0)
    ev["place"] = (F.loc[res, "position"].astype(float) <= 3).astype(float)

    code_w = {}
    for w in [*windows, 21, 730, 1095]:
        c = _windowed(F, ev, ["code_id"], w, ["run", "win"])
        code_w[w] = (c["win"] / c["run"].where(c["run"] > 0)).fillna(0.1)

    sr365 = {}
    for prefix, key, count_name in (("j", "jockey_id", "rides"), ("t", "trainer_id", "runs")):
        for w in windows:
            s = _windowed(F, ev, [key, "code_id"], w, ["run", "win", "exp"])
            out[f"{prefix}_sr_{w}"] = shrunk_rate(s["win"], s["run"], code_w[w], k)
            out[f"{prefix}_ae_{w}"] = shrunk_ae(s["win"], s["exp"], k)
            out[f"{prefix}_{count_name}_{w}"] = s["run"]
            if w == 365:
                sr365[prefix] = out[f"{prefix}_sr_{w}"]
        cs = _windowed(F, ev, [key, "course_id", "code_id"], 730, ["run", "win"])
        out[f"{prefix}_course_sr"] = shrunk_rate(cs["win"], cs["run"], code_w[730], k)

    t14 = _windowed(F, ev, ["trainer_id", "code_id"], 14, ["run", "place"])
    out["t_place_rate_14"] = (t14["place"] / t14["run"].where(t14["run"] > 0)).astype(float)
    t21 = _windowed(F, ev, ["trainer_id", "code_id"], 21, ["run", "win"])
    out["t_cold"] = ((t21["win"] == 0) & (t21["run"] >= 10)).astype(float)
    combo = _windowed(F, ev, ["jockey_id", "trainer_id", "code_id"], 730, ["run", "win"])
    out["jt_combo_sr"] = shrunk_rate(combo["win"], combo["run"], code_w[730], k)

    # Trainer records on special runner types (events filtered to those runs).
    fto = H["h_first_time_out"] == 1
    brk = H["h_days_since_run"] >= long_break
    hcap_runs_before = _hcap_runs_before(F)
    hdeb = (F["is_handicap"].astype(bool)) & (hcap_runs_before == 0)
    for name, mask in (("t_first_time_out_sr", fto), ("t_after_break_sr", brk), ("t_hcap_debut_sr", hdeb)):
        sub = ev[mask.loc[ev.index].to_numpy()]
        s = _windowed(F, sub, ["trainer_id", "code_id"], 1095, ["run", "win"])
        prior_c = _windowed(F, sub, ["code_id"], 1095, ["run", "win"])
        prior = (prior_c["win"] / prior_c["run"].where(prior_c["run"] > 0)).fillna(code_w[1095])
        out[name] = shrunk_rate(s["win"], s["run"], prior, k)

    out["j_claim_lbs"] = F["claim_lbs"].astype(float).fillna(0.0)

    # Jockey upgrade: today's jockey 365 day SR minus the SR (at today's date) of last time's jockey.
    g = F.groupby("horse_id", sort=False)
    last_j = g["jockey_id"].shift(1).where(g["date"].shift(1) < F["date"])
    tg = pd.DataFrame({"jockey_id": last_j, "code_id": F["code_id"], "date": F["date"]}, index=F.index)
    tg["start"] = F["date"] - pd.Timedelta(days=365)
    s = window_sums(ev, tg, ["jockey_id", "code_id"], ["run", "win"], "start", "date")
    last_sr = shrunk_rate(s["win"], s["run"], code_w[365], k)
    out["j_upgrade"] = sr365["j"] - last_sr
    return out


def _hcap_runs_before(F: pd.DataFrame) -> pd.Series:
    ev = F.loc[F["has_result"] & F["is_handicap"].astype(bool), ["horse_id", "date"]].assign(n=1.0)
    tg = F[["horse_id", "date"]]
    if ev.empty:
        return pd.Series(np.zeros(len(F)), index=F.index)
    return window_sums(ev, tg, ["horse_id"], ["n"], None, "date")["n"]
