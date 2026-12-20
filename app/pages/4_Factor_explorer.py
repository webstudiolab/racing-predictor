"""Factor explorer: strike rate, A/E, Impact Value and ROI by feature bin."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st
import ui

ui.setup_page("Factor explorer")
from racepred.features.build import feature_columns  # noqa: E402

feats = ui.hist_features()
if feats.empty:
    st.info("No historic features yet (built by retrain).")
    st.stop()
feats = feats[feats["won"].notna()]
c1, c2 = st.columns(2)
code = c1.selectbox("Code", ["flat", "jumps"])
d0, d1 = feats["date"].min().date(), feats["date"].max().date()
rng = c2.date_input("Date range", value=(d0, d1), format="DD/MM/YYYY")
df = feats[feats["code"] == code]
if isinstance(rng, tuple) and len(rng) == 2:
    df = df[(df["date"] >= pd.Timestamp(rng[0])) & (df["date"] <= pd.Timestamp(rng[1]))]
cols = feature_columns(df)
f1 = st.selectbox("Feature", cols, index=cols.index("h_form_decay") if "h_form_decay" in cols else 0)
f2 = st.selectbox("Second feature (optional)", ["(none)", *cols])


def binned(s: pd.Series) -> pd.Series:
    if s.nunique(dropna=True) <= 6:
        return s.astype("string").fillna("missing")
    b = pd.qcut(s, 5, duplicates="drop")
    return b.astype("string").fillna("missing")


def table(d: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    total_w, total_n = d["won"].sum(), len(d)
    d = d.assign(pnl=np.where(d["won"] == 1, d["sp_decimal"] - 1, -1.0))
    t = (
        d.groupby(keys, observed=True)
        .agg(runners=("won", "size"), winners=("won", "sum"), expected=("mkt_p", "sum"), pnl=("pnl", "sum"))
        .reset_index()
    )
    t["strike rate"] = t["winners"] / t["runners"]
    t["A/E"] = t["winners"] / t["expected"].where(t["expected"] > 0)
    t["Impact Value"] = (t["winners"] / total_w) / (t["runners"] / total_n) if total_w else np.nan
    t["ROI at SP"] = t["pnl"] / t["runners"]
    return t.drop(columns=["expected", "pnl"]).round(3)


df = df.assign(bin1=binned(df[f1]))
keys = ["bin1"]
if f2 != "(none)":
    df = df.assign(bin2=binned(df[f2]))
    keys.append("bin2")
ui.section("Bins", f1 if len(keys) == 1 else f"{f1} × {f2}")
st.dataframe(
    table(df, keys).rename(columns={"bin1": f1, "bin2": f2}), hide_index=True, use_container_width=True
)
