"""Race context, draw bias and pace (spec 8.6)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.features.common import window_sums

RACE_TYPES = ["Hurdle", "Chase", "NH Flat"]


def dist_band(f: pd.Series) -> pd.Series:
    return pd.cut(f.astype(float), [-np.inf, 6, 8, 12, np.inf], labels=[0, 1, 2, 3]).astype(float)


def fs_band(n: pd.Series) -> pd.Series:
    return pd.cut(n.astype(float), [-np.inf, 8, 12, np.inf], labels=[0, 1, 2]).astype(float)


def draw_third(draw: pd.Series, fs: pd.Series) -> pd.Series:
    r = draw.astype(float) / fs.astype(float)
    return pd.cut(r, [-np.inf, 1 / 3, 2 / 3, np.inf], labels=[0, 1, 2]).astype(float)


def context_features(F: pd.DataFrame, H: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=F.index)
    out["r_field_size"] = F["r_field_size"].astype(float)
    out["r_class"] = F["race_class"].astype(float)
    out["r_is_handicap"] = F["is_handicap"].astype(float)
    out["r_distance_f"] = F["distance_f"].astype(float)
    out["r_going_index"] = F["going_index"].astype(float)
    out["r_surface_aw"] = (F["surface"].astype("string") == "AW").astype(float)
    for rt in RACE_TYPES:
        out[f"r_race_type_{rt.lower().replace(' ', '_')}"] = (F["race_type"].astype("string") == rt).astype(
            float
        )
    out["r_prize_log"] = np.log1p(F["prize_gbp"].astype(float))
    front = (H["h_style_mean4"] <= 1.5).astype(float)
    out["r_pace_pressure"] = front.groupby(F["race_id"]).transform("sum")
    out["h_style_x_pace"] = H["h_style_mean4"] * out["r_pace_pressure"]
    out["d_draw_bias"] = draw_bias(F)
    return out


def draw_bias(F: pd.DataFrame, k: float = 50.0, min_runners: int = 200) -> pd.Series:
    """Flat only. Shrunk win rate of the runner's draw third over the 5 years before 1 January of the race
    year, divided by the bucket's overall rate."""
    flat = (F["code"] == "flat") & F["draw"].notna()
    X = pd.DataFrame(
        {
            "course_id": F["course_id"],
            "db": dist_band(F["distance_f"]),
            "fb": fs_band(F["r_field_size"]),
            "gg": F["going_group"].map({"firm_good": 0, "soft_heavy": 1, "aw": 2}),
            "third": draw_third(F["draw"], F["r_field_size"]),
            "date": F["date"],
        },
        index=F.index,
    )
    X["end"] = pd.to_datetime(F["date"].dt.year.astype(str) + "-01-01")
    X["start"] = X["end"] - pd.DateOffset(years=5)
    ev = X[flat & F["has_result"]].assign(run=1.0, win=F.loc[flat & F["has_result"], "won"].astype(float))
    if ev.empty:
        return pd.Series(np.nan, index=F.index)
    tg = X[flat]
    bucket = ["course_id", "db", "fb", "gg"]
    b = window_sums(ev, tg, bucket, ["run", "win"], "start", "end")
    t = window_sums(ev, tg, [*bucket, "third"], ["run", "win"], "start", "end")
    brate = b["win"] / b["run"].where(b["run"] > 0)
    trate = (t["win"] + k * brate) / (t["run"] + k)
    val = (trate / brate.where(brate > 0)).where(b["run"] >= min_runners)
    return val.reindex(F.index)
