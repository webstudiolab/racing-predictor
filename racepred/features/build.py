"""Orchestrates all feature groups (spec 8). Leakage rule 8.1 holds by construction (see common.py)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.features.context import context_features
from racepred.features.horse import horse_features
from racepred.features.opposition import opposition_features
from racepred.features.pedigree import pedigree_features
from racepred.features.people import people_features
from racepred.features.within_race import within_race_features
from racepred.parse.lengths import lb_per_length

LABEL_COLS = [
    "race_id",
    "horse_id",
    "date",
    "code",
    "region",
    "won",
    "position",
    "sp_decimal",
    "mkt_p",
    "dead_heat",
    "status",
]


def prepare_frame(races: pd.DataFrame, runners: pd.DataFrame) -> pd.DataFrame:
    F = runners.merge(races, on="race_id", how="inner", suffixes=("", "_race"))
    if "non_runner" in F.columns:
        F = F[~F["non_runner"].fillna(False).astype(bool)]
    for c in (
        "won",
        "position",
        "beaten_lengths",
        "rpr",
        "ts",
        "sp_decimal",
        "style_score",
        "sp_fav",
        "status",
        "dead_heat",
    ):
        if c not in F.columns:
            F[c] = np.nan
    for c in F.columns:
        dt_ = F[c].dtype
        if isinstance(dt_, pd.api.extensions.ExtensionDtype) and dt_.kind in "iufb":
            F[c] = F[c].astype("float64")
    F["date"] = pd.to_datetime(F["date"]).astype("datetime64[ns]")
    F["has_result"] = F["status"].notna() & F["won"].notna()
    F["won"] = pd.to_numeric(F["won"], errors="coerce").where(F["has_result"])
    F["r_field_size"] = F.groupby("race_id")["horse_id"].transform("count")
    pos = pd.to_numeric(F["position"], errors="coerce")
    fs = F["r_field_size"].astype(float)
    finished = (F["status"].astype("string") == "finished").fillna(False).astype(bool)
    form = np.where(fs <= 1, 1.0, 1 - (pos - 1) / (fs - 1).where(fs > 1))
    F["form"] = np.where(finished, form, 0.0)
    F["form"] = F["form"].where(F["has_result"])
    F["nonfinish"] = (~finished).astype(float).where(F["has_result"])
    lbpl = np.array(
        [
            lb_per_length(c, d if pd.notna(d) else 8.0)
            for c, d in zip(F["code"], F["distance_f"], strict=False)
        ]
    )
    cap = float(cfg("features", "lbs_behind_cap"))
    F["lbs_behind"] = np.minimum(pd.to_numeric(F["beaten_lengths"], errors="coerce") * lbpl, cap)
    inv = 1.0 / pd.to_numeric(F["sp_decimal"], errors="coerce").where(lambda s: s > 1)
    F["mkt_p"] = inv / inv.groupby(F["race_id"]).transform("sum")
    orr = pd.to_numeric(F["or_rating"], errors="coerce")
    F["race_strength"] = orr.groupby(F["race_id"]).transform(lambda s: s.nlargest(3).mean())
    F["code_id"] = (F["code"] == "jumps").astype("int64")
    F["surface_code"] = (F["surface"].astype("string") == "AW").astype("int64")
    for c in (
        "rpr",
        "ts",
        "style_score",
        "or_rating",
        "distance_f",
        "going_index",
        "race_class",
        "course_id",
    ):
        F[c] = pd.to_numeric(F[c], errors="coerce").astype(float)
    F = F.sort_values(["horse_id", "date", "off_utc", "race_id"], kind="mergesort").reset_index(drop=True)
    return F


def build_features(
    races: pd.DataFrame,
    runners: pd.DataFrame,
    half_life: float | None = None,
    k: float | None = None,
    target_mask: pd.Series | None = None,
) -> pd.DataFrame:
    """Features for every runner in races/runners (history and targets together)."""
    half_life = float(half_life or cfg("features", "decay_half_life_days_default"))
    k = float(k or cfg("features", "shrinkage_k"))
    F = prepare_frame(races, runners)
    H = horse_features(F, half_life)
    OPP = opposition_features(F, H)
    P = people_features(F, H, k)
    C = context_features(F, H)
    G = pedigree_features(F, H, k)
    X = pd.concat([H.drop(columns=["_race_strength_decay"]), OPP, P, C, G], axis=1)
    W = within_race_features(X, F["race_id"])
    labels = F[[c for c in LABEL_COLS if c in F.columns]].copy()
    out = pd.concat([labels, X, W], axis=1)
    return out.sort_values(["race_id", "horse_id"], kind="mergesort").reset_index(drop=True)


def feature_columns(df: pd.DataFrame) -> list[str]:
    prefixes = ("h_", "o_", "j_", "t_", "jt_", "r_", "d_", "p_")
    return [c for c in df.columns if c.startswith(prefixes)]
