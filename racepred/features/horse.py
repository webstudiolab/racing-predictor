"""Horse features (spec 8.3). Input frame is sorted by horse, date, off time, race."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.features.common import window_sums

SEXES = ["c", "f", "g", "h", "m", "r"]


def season_start(dates: pd.Series, codes: pd.Series) -> pd.Series:
    y = dates.dt.year
    jan1 = pd.to_datetime(y.astype(str) + "-01-01")
    may1 = pd.to_datetime(y.astype(str) + "-05-01")
    may_prev = pd.to_datetime((y - 1).astype(str) + "-05-01")
    jumps_start = may1.where(dates >= may1, may_prev)
    return jan1.where(codes == "flat", jumps_start)


def horse_features(F: pd.DataFrame, half_life: float) -> pd.DataFrame:
    K = int(cfg("features", "horse_max_runs"))
    max_days = int(cfg("features", "horse_max_days"))
    long_break = int(cfg("features", "long_break_days"))
    out = pd.DataFrame(index=F.index)
    g = F.groupby("horse_id", sort=False)
    date = F["date"]

    acc = {name: [np.zeros(len(F)), np.zeros(len(F))] for name in ("form", "lbs", "rpr", "ts", "strength")}
    best_rpr = np.full(len(F), np.nan)
    best_ts = np.full(len(F), np.nan)
    rpr3_sum, rpr3_n = np.zeros(len(F)), np.zeros(len(F))
    nf5_sum, nf5_n = np.zeros(len(F)), np.zeros(len(F))
    style_sum, style_n = np.zeros(len(F)), np.zeros(len(F))
    dist_wins = np.zeros(len(F))
    cd_win = np.zeros(len(F))
    gform_sum, gform_n = np.zeros(len(F)), np.zeros(len(F))
    form_all_sum, form_all_n = np.zeros(len(F)), np.zeros(len(F))

    for k in range(1, K + 1):
        ld = g["date"].shift(k)
        valid = (ld < date).to_numpy()
        days = (date - ld).dt.days.to_numpy(dtype=float)
        in_win = valid & (days <= max_days)
        w = np.where(in_win, 0.5 ** (days / half_life), 0.0)
        for name, col in (
            ("form", "form"),
            ("lbs", "lbs_behind"),
            ("rpr", "rpr"),
            ("ts", "ts"),
            ("strength", "race_strength"),
        ):
            v = g[col].shift(k).to_numpy(dtype=float)
            ok = in_win & ~np.isnan(v)
            acc[name][0] += np.where(ok, w * np.nan_to_num(v), 0.0)
            acc[name][1] += np.where(ok, w, 0.0)
        in365 = valid & (days <= 365)
        for arr, col in ((best_rpr, "rpr"), (best_ts, "ts")):
            v = g[col].shift(k).to_numpy(dtype=float)
            v = np.where(in365, v, np.nan)
            np.fmax(arr, v, out=arr)
        rv = g["rpr"].shift(k).to_numpy(dtype=float)
        take = valid & ~np.isnan(rv) & (rpr3_n < 3)
        rpr3_sum += np.where(take, np.nan_to_num(rv), 0)
        rpr3_n += take
        if k <= 5:
            nf = g["nonfinish"].shift(k).to_numpy(dtype=float)
            ok = valid & ~np.isnan(nf)
            nf5_sum += np.where(ok, np.nan_to_num(nf), 0)
            nf5_n += ok
        sv = g["style_score"].shift(k).to_numpy(dtype=float)
        take = valid & ~np.isnan(sv) & (style_n < 4)
        style_sum += np.where(take, np.nan_to_num(sv), 0)
        style_n += take
        lw = g["won"].shift(k).to_numpy(dtype=float)
        ldist = g["distance_f"].shift(k).to_numpy(dtype=float)
        lcourse = g["course_id"].shift(k).to_numpy(dtype=float)
        near = valid & (np.abs(ldist - F["distance_f"].to_numpy(dtype=float)) <= 1.0)
        won_k = np.nan_to_num(lw) == 1
        dist_wins += near & won_k
        cd_win = np.maximum(
            cd_win, (near & won_k & (lcourse == F["course_id"].to_numpy(dtype=float))).astype(float)
        )
        lf = g["form"].shift(k).to_numpy(dtype=float)
        lgi = g["going_index"].shift(k).to_numpy(dtype=float)
        okf = in_win & ~np.isnan(lf)
        form_all_sum += np.where(okf, np.nan_to_num(lf), 0)
        form_all_n += okf
        okg = okf & (np.abs(lgi - F["going_index"].to_numpy(dtype=float)) <= 1.0)
        gform_sum += np.where(okg, np.nan_to_num(lf), 0)
        gform_n += okg

    def ratio(a, b):
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(b > 0, a / np.where(b > 0, b, 1), np.nan)

    out["h_form_decay"] = ratio(*acc["form"])
    out["h_lbs_behind_decay"] = ratio(*acc["lbs"])
    out["h_rpr_decay"] = ratio(*acc["rpr"])
    out["h_ts_decay"] = ratio(*acc["ts"])
    strength_decay = ratio(*acc["strength"])
    out["h_rpr_best_365"] = best_rpr
    out["h_ts_best_365"] = best_ts
    out["h_rpr_mean_last3"] = ratio(rpr3_sum, rpr3_n)
    out["h_nonfinish_rate_5"] = ratio(nf5_sum, nf5_n)
    out["h_style_mean4"] = ratio(style_sum, style_n)
    out["h_dist_wins"] = dist_wins
    out["h_cd_winner"] = cd_win
    gdiff = ratio(gform_sum, gform_n) - ratio(form_all_sum, form_all_n)
    out["h_going_form_diff"] = np.where(gform_n >= 2, gdiff, np.nan)

    # Last run (any age)
    l1_date = g["date"].shift(1)
    l1_ok = l1_date < date
    days_since = (date - l1_date).dt.days.where(l1_ok)

    def last(col: str) -> pd.Series:
        return g[col].shift(1).where(l1_ok)

    out["h_days_since_run"] = days_since
    out["h_rpr_last"] = last("rpr")
    out["h_ts_last"] = last("ts")
    out["h_or"] = F["or_rating"].astype(float)
    out["h_or_change_last"] = out["h_or"] - last("or_rating").astype(float)
    win_or = F["or_rating"].astype(float).where(F["won"] == 1)
    last_win_or = (
        win_or.groupby(F["horse_id"], sort=False).shift(1).groupby(F["horse_id"], sort=False).ffill()
    )
    out["h_or_vs_last_win_or"] = out["h_or"] - last_win_or
    out["h_rpr_best_minus_or"] = out["h_rpr_best_365"] - out["h_or"]
    out["h_class_move"] = last("race_class").astype(float) - F["race_class"].astype(float)
    out["h_dist_change_f"] = F["distance_f"].astype(float) - last("distance_f").astype(float)
    out["h_code_switch"] = (
        (last("race_type").astype("string") != F["race_type"].astype("string")).where(l1_ok).astype(float)
    )
    out["h_beaten_fav_last"] = (
        (last("sp_fav").astype(float).fillna(0).astype(bool) & (last("won").fillna(0) != 1))
        .where(l1_ok)
        .astype(float)
    )
    out["h_sp_logprob_last"] = np.log(last("mkt_p").astype(float))

    # Window counts over all history (leakage safe window sums)
    ev = F.loc[F["has_result"], ["horse_id", "course_id", "surface_code", "date"]].assign(
        run=1.0, win=F.loc[F["has_result"], "won"].astype(float)
    )
    tg = F[["horse_id", "course_id", "surface_code", "date"]].copy()
    tg["start365"] = F["date"] - pd.Timedelta(days=365)
    tg["season"] = season_start(F["date"], F["code"])
    tot = window_sums(ev, tg, ["horse_id"], ["run", "win"], None, "date")
    out["h_runs_total"] = tot["run"]
    w365 = window_sums(ev, tg, ["horse_id"], ["run", "win"], "start365", "date")
    out["h_runs_365"] = w365["run"]
    out["h_wins_365"] = w365["win"]
    out["h_season_runs"] = window_sums(ev, tg, ["horse_id"], ["run"], "season", "date")["run"]
    course = window_sums(ev, tg, ["horse_id", "course_id"], ["run", "win"], None, "date")
    out["h_course_runs"] = course["run"]
    out["h_course_wins"] = course["win"]
    out["h_surface_runs"] = window_sums(ev, tg, ["horse_id", "surface_code"], ["run"], None, "date")["run"]
    out["h_first_time_out"] = (out["h_runs_total"] == 0).astype(float)
    out["h_long_break"] = (
        (out["h_days_since_run"] >= long_break).astype(float).where(out["h_days_since_run"].notna(), 0.0)
    )

    # From today's card
    out["h_age"] = F["age"].astype(float)
    sex = F["sex"].astype("string").str.lower()
    for s in SEXES:
        out[f"h_sex_{s}"] = (sex == s).astype(float)
    out["h_weight_lbs"] = F["weight_lbs"].astype(float)
    out["h_headgear_first_time"] = F["headgear_first_time"].astype(float)
    out["h_headgear_any"] = F["headgear"].notna().astype(float)
    out["_race_strength_decay"] = strength_decay
    return out
