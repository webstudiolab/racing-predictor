"""Race page: runner table, top factors per runner, result if finished."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st
import ui

ui.setup_page("Race")

day = st.date_input("Date", value=ui.london_today(), format="DD/MM/YYYY")
races, runners = ui.cards(day)
if races.empty:
    st.info("No racecards stored for this date.")
    st.stop()
gb = races[races["region"] == "GB"].sort_values("off_utc")
labels = {f"{r.off_time_london} {r.course} – {r.race_name}": r.race_id for r in gb.itertuples()}
choice = st.selectbox("Race", list(labels))
race_id = labels[choice]
race = gb[gb["race_id"] == race_id].iloc[0]
preds = ui.read_parquet(f"predictions/date={day.isoformat()}/latest.parquet")
p = preds[preds["race_id"] == race_id] if len(preds) else pd.DataFrame()
rr = runners[(runners["race_id"] == race_id) & (~runners["non_runner"])][
    ["horse_id", "horse", "jockey", "trainer", "draw", "weight_lbs", "or_rating"]
]
t = (
    rr.merge(p, on="horse_id", how="left")
    if len(p)
    else rr.assign(p_final=np.nan, p_market=np.nan, price=np.nan, ev=np.nan, value_flag=False)
)

res_r, res_u = ui.results(day, day)
result = (
    res_u[res_u["race_id"] == race_id][["horse_id", "position", "status", "sp_decimal"]]
    if len(res_u)
    else pd.DataFrame()
)
if len(result):
    t = t.merge(result, on="horse_id", how="left")

ui.section("Runners", f"{race['course']} {race['off_time_london']}")
show = pd.DataFrame(
    {
        "Horse": t["horse"], "Jockey": t["jockey"], "Trainer": t["trainer"], "Draw": t["draw"], "OR": t["or_rating"],
        "Model %": (t["p_final"].astype(float) * 100).round(1), "Market %": (t["p_market"].astype(float) * 100).round(1),
        "EV %": (t["ev"].astype(float) * 100).round(1), "Value": t["value_flag"].fillna(False).astype(bool),
    }
)  # fmt: skip
show = ui.add_price_columns(
    show, t["price"], t["price_source"] if "price_source" in t else pd.Series([None] * len(t))
)
if len(result):
    show["Finished"] = t["position"].astype("Int64").astype(str).where(t["position"].notna(), t["status"])
    show["SP"] = t["sp_decimal"]
st.dataframe(
    ui.highlight_value(show.sort_values("Model %", ascending=False)),
    hide_index=True,
    width="stretch",
)

ui.section("Factors", "What pushes each runner's chance up and down")
feats = ui.read_parquet(f"features/day/date={day.isoformat()}/data.parquet")
bundle = ui.model_bundle(race["code"])
if feats.empty or bundle is None:
    st.info("Features or model not available for this race.")
    st.stop()
f = feats[feats["race_id"] == race_id].sort_values("horse_id").reset_index(drop=True)
sa = bundle["stage_a"]
contrib = sa.contributions(f)
names = sa.features
st.caption(
    "Conditional logit: coefficient × standardised value."
    if sa.algo == "clogit"
    else "LightGBM: SHAP values (pred_contrib)."
)
horse_names = dict(zip(runners["horse_id"], runners["horse"], strict=False))
for i, row in f.iterrows():
    c = pd.Series(contrib[i], index=names)
    up = c.sort_values(ascending=False).head(5)
    down = c.sort_values().head(5)
    with st.expander(horse_names.get(row["horse_id"], str(row["horse_id"]))):
        a, b = st.columns(2)
        a.markdown("**Pushing up**")
        a.dataframe(up.rename("effect").round(3).to_frame(), width="stretch")
        b.markdown("**Pushing down**")
        b.dataframe(down.rename("effect").round(3).to_frame(), width="stretch")
